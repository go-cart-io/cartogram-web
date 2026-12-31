"""Offline browser tests. No real measurement ID, Google scripts, or network required."""

import os

import pytest
import settings
from playwright.sync_api import expect, sync_playwright
from tools.ga4_review import Capture, ORIGIN, visit
from web import create_app

FRAME = 'iframe[title="Analytics"]'
CONSENT = "**/api/v1/consent"
ID = "G-TEST123456"

# Model a tag that tries to flush an already queued event when its frame closes,
# even after ga-disable is set. Both requests must be blocked by the browser.
TAG = """
    window.readyToFlush = true;
    const owner = window.parent;
    addEventListener("pagehide", () => {
        owner.closedFrames = (owner.closedFrames || 0) + 1;
        if (!window['ga-disable-G-TEST123456']) {
            owner.flushedWhileAttached = !!window.frameElement?.isConnected;
        }
        const url = "https://www.google-analytics.com/g/collect?tid=G-TEST123456&npa=1";
        navigator.sendBeacon(url + "&en=beacon");
        fetch(url + "&en=fetch", {keepalive: true}).catch(() => {});
    });
"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM_PATH"),
            proxy={"server": "http://127.0.0.1:1", "bypass": "<-loopback>"},
            args=["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-quic"],
        )
        yield instance
        instance.close()


@pytest.fixture
def session(browser, monkeypatch):
    monkeypatch.setattr(settings, "CARTOGRAM_GA_TRACKING_ID", ID)
    app = create_app(
        dict(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://", RATELIMIT_ENABLED=False)
    )
    capture = Capture(
        dict(
            measurement=ID, scripts={ID: TAG}, policy="frame-src 'self'", referrer="no-referrer"
        ),
        app.test_client(use_cookies=False),
    )
    ctx = capture.attach(browser)
    try:
        yield ctx, capture
    finally:
        ctx.close()


def ready(page):
    page.wait_for_function(
        """() => document.querySelector('iframe[title="Analytics"]')?.contentWindow.readyToFlush"""
    )


def choose(page, name):
    page.get_by_role("button", name=name, exact=True).click()


@pytest.mark.parametrize("early_response", [False, True])
def test_preview_allows_the_consented_batch(session, early_response):
    ctx, capture = session
    page = ctx.new_page()
    if early_response:
        # A page route answers before the context route. The review must still
        # see each attempt once, as when a frame disappears during navigation.
        page.route("**/g/collect?*", lambda route: route.fulfill(status=204))
    visit(page, "/cookies")
    choose(page, "Accept")
    ready(page)
    with page.expect_request("**/g/collect?*&en=fetch"), page.expect_request(
        "**/g/collect?*&en=beacon"
    ):
        page.evaluate("Tracking.beforePreview()")
    expect(page.locator(FRAME)).to_have_count(0)
    assert page.evaluate("window.flushedWhileAttached")
    assert sorted(e["en"] for e in capture.events) == ["beacon", "fetch"]
    assert not capture.issues


def test_preview_does_not_depend_on_an_analytics_response(session):
    ctx, capture = session
    page = ctx.new_page()
    visit(page, "/cookies")
    choose(page, "Accept")
    ready(page)
    page.evaluate("""() => {
        const tag = document.querySelector('iframe[title="Analytics"]').contentWindow;
        tag.finishMeasurement = () => {};
        Tracking.beforePreview().then(() => window.previewReady = true);
    }""")
    page.wait_for_function("window.previewReady", timeout=1500)
    expect(page.locator(FRAME)).to_have_count(0)
    assert not capture.events


def test_preview_checks_for_withdrawal_before_flushing(session):
    ctx, capture = session
    page = ctx.new_page()
    visit(page, "/cookies")
    choose(page, "Accept")
    ready(page)
    # Model a withdrawal visible in shared storage before its notification.
    page.evaluate("""() => {
        localStorage.setItem('go-cart:analytics-off', String(Date.now() + 60000));
        return Tracking.beforePreview();
    }""")
    expect(page.locator(FRAME)).to_have_count(0)
    assert not page.evaluate("window.flushedWhileAttached")
    assert not capture.events


@pytest.mark.parametrize("broadcast", [True, False])
def test_withdrawal_blocks_queued_requests_even_if_save_fails(session, broadcast):
    ctx, capture = session
    if not broadcast:
        ctx.add_init_script(
            "Object.defineProperty(window, 'BroadcastChannel', {value: undefined})"
        )
    page, other = ctx.new_page(), ctx.new_page()
    visit(page, "/cookies")
    choose(page, "Accept")
    ready(page)
    visit(other, "/")
    ready(other)
    pending = []
    page.route(CONSENT, pending.append, times=1)
    with page.expect_request(CONSENT):
        choose(page, "Opt Out")
    for tab in (page, other):
        expect(tab.locator(FRAME)).to_have_count(0)
        assert tab.evaluate("window.closedFrames") == 1
        tab.evaluate("Tracking.download('csv')")
    assert len(pending) == 1
    pending[0].fulfill(status=503)
    expect(page.locator("#cookie-status")).to_contain_text("try again")
    # The server still sees a valid consent cookie. Test a new page and a restore.
    other.reload()
    other.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))")
    expect(other.locator(FRAME)).to_have_count(0)
    assert capture.requests == ["tag", "tag"]
    choose(page, "Accept")
    ready(page)
    assert capture.requests.count("collect") == 0


def test_withdrawal_reaches_open_tabs_when_storage_is_blocked(session):
    ctx, capture = session
    ctx.add_init_script("""
        Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('Denied', 'SecurityError'); }
        });
    """)
    page, other = ctx.new_page(), ctx.new_page()
    visit(page, "/cookies")
    choose(page, "Accept")
    ready(page)
    visit(other, "/")
    ready(other)
    pending = []
    page.route(CONSENT, pending.append, times=1)
    with page.expect_request(CONSENT):
        choose(page, "Opt Out")
    for tab in (page, other):
        expect(tab.locator(FRAME)).to_have_count(0)
        assert not tab.evaluate("Tracking.canMeasure()")
    capture.local(pending.pop(), "/api/v1/consent")
    expect(page.get_by_role("button", name="Accept", exact=True)).to_be_enabled()
    other.reload()
    expect(other.locator(FRAME)).to_have_count(0)
    assert capture.requests == ["tag", "tag"]


def test_old_accept_response_cannot_restart_a_withdrawn_session(session):
    ctx, capture = session
    first, second = ctx.new_page(), ctx.new_page()
    for page in (first, second):
        visit(page, "/cookies")
    pending = []
    first.route(CONSENT, pending.append, times=1)
    with first.expect_request(CONSENT):
        choose(first, "Accept")
    with second.expect_response(CONSENT):
        choose(second, "Opt Out")
    expect(first.locator("#cookie-status")).to_contain_text("opted out")
    capture.local(pending.pop(), "/api/v1/consent")
    expect(first.get_by_role("button", name="Accept", exact=True)).to_be_enabled()
    first.reload()
    for page in (first, second):
        expect(page.locator(FRAME)).to_have_count(0)
        assert not page.evaluate("Tracking.canMeasure()")
    assert not capture.requests
