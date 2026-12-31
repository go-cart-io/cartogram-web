"""Offline browser tests. No real measurement ID, Google scripts, or network required."""

import os
from pathlib import Path
from queue import Queue
from threading import Thread

import pytest
import settings
from flask import Flask, request
from playwright.sync_api import expect, sync_playwright
from tools.ga4_review import Capture, ORIGIN, visit
from web import create_app
from werkzeug.serving import make_server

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
            ignore_default_args=["--disable-back-forward-cache"],
            channel="chromium",
            args=[
                "--proxy-server=http://127.0.0.1:1",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "--disable-quic",
            ],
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


@pytest.mark.parametrize("withdraw", [False, True])
def test_download_before_cached_navigation(browser, withdraw):
    # A cached page can send a beacon after Playwright detaches from its frame.
    # Count deliveries on loopback instead of intercepting the request.
    app = Flask(__name__, static_folder=None)
    deliveries = Queue()
    script = Path(__file__).resolve().parents[1] / "internal/static/tracking.js"

    @app.get("/")
    def preview():
        return f"""
            <button onclick="Tracking.download('csv'); location.href='/away'">Leave</button>
            <script>addEventListener('pageshow', e => window.restored = e.persisted)</script>
            <script data-page="preview" data-preference="track">{script.read_text()}</script>
        """

    @app.get("/analytics/preview")
    def frame():
        return """
            <script>
                window.readyToFlush = true;
                let pending;
                window.recordDownload = ext => pending = ext;
                window.stopMeasurement = () => pending = null;
                addEventListener("pagehide", () => {
                    if (pending) navigator.sendBeacon("/collect", pending);
                });
            </script>
        """

    @app.post("/collect")
    def collect():
        deliveries.put(request.get_data(as_text=True))
        return "", 204

    @app.get("/away")
    def away():
        return '<button onclick="history.back()">Back</button>'

    with make_server("127.0.0.1", 0, app, threaded=True) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        page = browser.new_page()
        try:
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            ready(page)
            page.locator(FRAME).evaluate("frame => window.oldFrame = frame")
            choose(page, "Leave")
            assert deliveries.get(timeout=3) == "csv"
            if withdraw:
                page.evaluate(
                    "localStorage.setItem('go-cart:analytics-off', Date.now() + 60000)"
                )
            choose(page, "Back")
            page.wait_for_function("window.restored === true", timeout=4000)
            assert page.evaluate("!window.oldFrame.isConnected")
            if withdraw:
                expect(page.locator(FRAME)).to_have_count(0)
            else:
                ready(page)
            assert deliveries.empty()
        finally:
            page.close()
            server.shutdown()
            thread.join()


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
