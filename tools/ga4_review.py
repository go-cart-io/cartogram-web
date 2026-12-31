"""Capture public tag code separately, then test GA4 with all browser traffic intercepted."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import parse_qsl, unquote_plus, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / ".scratch" / "ga4-public.json"
ORIGIN = "https://go-cart.io"
LOADER = "https://www.googletagmanager.com/gtag/js?id="
ID = r"G-[A-Z0-9]{4,20}"


def public_file(url):
    # No browser profile, cookies, redirect following, or script execution.
    result = subprocess.run(
        ["curl", "-q", "-fsS", "--max-time", "30", "--dump-header", "-", url],
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise SystemExit("Failed to fetch public file from " + urlsplit(url).hostname)
    header, body = result.stdout.split(b"\r\n\r\n", 1)
    if not re.match(rb"HTTP/\S+ 200\b", header):
        raise SystemExit("Expected an HTTP 200 response")
    return re.sub(r"\r?\n[ \t]+", " ", header.decode()), body.decode()


def fetch():
    headers, home = public_file(ORIGIN + "/")
    policy = re.search(r"(?im)^content-security-policy:[ \t]*(.+?)\r?$", headers)
    if not policy:
        raise SystemExit("Missing production Content Security Policy")
    referrer = re.search(r"(?im)^referrer-policy:[ \t]*(.+?)\r?$", headers)
    match = re.search(re.escape(LOADER) + r"(UA-\d+-\d+|" + ID + r')["\']', home)
    scripts = {}
    if match:
        deployed = match[1]
        scripts[deployed] = public_file(LOADER + deployed)[1]
    ids = set(re.findall(r"\b" + ID + r"\b", "".join(scripts.values())))
    measurement = os.getenv("CARTOGRAM_GA_TRACKING_ID") or (ids.pop() if len(ids) == 1 else "")
    if not re.fullmatch(ID, measurement):
        raise SystemExit("Set CARTOGRAM_GA_TRACKING_ID to the verified GA4 stream ID")
    if measurement not in scripts:
        scripts[measurement] = public_file(LOADER + measurement)[1]
    snapshot = dict(
        referrer=referrer[1].strip() if referrer else "strict-origin-when-cross-origin",
        measurement=measurement,
        scripts=scripts,
        policy=policy[1].strip(),
        home=home,
        tracking=public_file(ORIGIN + "/static/tracking.js")[1],
    )
    SNAPSHOT.parent.mkdir(mode=0o700, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(snapshot))
    print("Saved public tag scripts and site policy for offline use.", len(scripts), "scripts")


MAP = "conterminous_usa_by_state_since_1959"
KEY = "ProbeKey82"
TITLE = "ProbeTitle83"
VALUE = "76192483"
QUERY = "?by=ProbeVariable84"
TAG_HOST = "www.googletagmanager.com"
# One marker prefix for paths, file/column names, titles, referrer, errors, and links.
FORBIDDEN = (
    "probe",
    VALUE,
    "/userdata/",
    "/view/key/",
    "/edit/key/",
    "population",
    "geographic area",
)


def hits(url, body):
    """GA4 can put common parameters on the URL and one event per POST line."""
    common = dict(parse_qsl(url.query, keep_blank_values=True))
    for line in body.splitlines() or [""]:
        yield common | dict(parse_qsl(line, keep_blank_values=True))


def is_collection(url):
    host = url.hostname or ""
    return (
        url.scheme == "https"
        and url.port in (None, 443)
        and url.path == "/g/collect"
        and (
            host in {"analytics.google.com", TAG_HOST}
            or host.endswith((".google-analytics.com", ".analytics.google.com"))
        )
    )


def frame_proxy_policy(captured, sources):
    """Render the deployment header only after checking its ordinary-page default."""
    header = (ROOT / "deploy/nginx/go-cart-csp-header.conf").read_text()
    template = re.search(r'^add_header Content-Security-Policy "([^"]+)" always;', header, re.M)
    if not template:
        raise SystemExit("Could not read the Nginx policy template")
    default = template[1].replace("$go_cart_ga_sources", "https://www.google-analytics.com")
    if default.split() != captured.split():
        raise SystemExit("Reconcile the current site policy with the Nginx template first")
    return template[1].replace("$go_cart_ga_sources", sources)


class Capture:
    def __init__(self, snapshot, client, baseline=False):
        self.snapshot = snapshot
        self.client = client
        self.baseline = baseline
        self.generation = None
        self.uploads = 0
        self.requests = []
        self.events = []
        self.issues = set()
        self.cdn = {}
        for pkg in json.loads((ROOT / "frontend/cdn-packages.json").read_text()):
            self.cdn["/npm/" + pkg["name"] + "@"] = (
                ROOT / "frontend/node_modules" / pkg["name"] / pkg["path"]
            )

    def observe(self, request):
        url = urlsplit(request.url)
        body = (request.post_data_buffer or b"").decode("utf-8", errors="replace")
        headers = request.all_headers()
        raw = request.url + "\n" + json.dumps(headers) + "\n" + body
        for _ in range(3):
            raw = unquote_plus(raw)
            if any(marker in raw.lower() for marker in FORBIDDEN):
                self.issues.add("synthetic marker or map path in " + url.hostname)
        if headers.get("referer"):
            marker = " with synthetic query" if "ProbeVariable84" in headers["referer"] else ""
            self.issues.add("HTTP Referer" + marker + " on " + url.hostname)
        if url.hostname == TAG_HOST and url.path == "/gtag/js":
            self.requests.append("tag")
            key = dict(parse_qsl(url.query)).get("id")
            if not self.baseline and key != self.snapshot["measurement"]:
                self.issues.add("wrong tag ID")
            return self.snapshot["scripts"].get(key)
        if is_collection(url):
            self.requests.append("collect")
            for event in hits(url, body):
                if event.get("tid") != self.snapshot["measurement"]:
                    self.issues.add("wrong destination")
                if not event.get("en"):
                    self.issues.add("unrecognised payload")
                if event.get("dr") or any(
                    field.startswith(("ep.file_name", "ep.link_", "ep.error"))
                    for field in event
                ):
                    self.issues.add("referrer, filename, link, or error parameter")
                self.events.append(event)
                if self.baseline:
                    print(
                        "  Legacy",
                        event.get("en"),
                        "synthetic markers in",
                        [k for k in ("dl", "dt", "dr") if "probe" in event.get(k, "").lower()],
                    )
                elif event.get("npa") != "1":
                    self.issues.add("missing non-personalisation flag")
            return None
        self.requests.append("other")
        self.issues.add("unexpected request to " + url.hostname)
        return None

    def route(self, route):
        # Every request ends here. Never forward a browser request to the network.
        req = route.request
        url = urlsplit(req.url)
        if req.url.startswith(ORIGIN + "/"):
            return self.local(route, url.path)
        if url.hostname == "cdn.jsdelivr.net":
            for prefix, path in self.cdn.items():
                if url.path.startswith(prefix):
                    return route.fulfill(path=path, content_type="application/javascript")
        if (
            url.hostname in {"fonts.googleapis.com", "cdnjs.cloudflare.com"}
            and req.resource_type == "stylesheet"
        ):
            return route.fulfill(body="", content_type="text/css")
        if url.hostname == "example.invalid":
            return route.fulfill(
                body="Synthetic outbound destination", content_type="text/html"
            )
        # Collection attempts are counted by the request listener, even if the
        # originating frame disappears before this route can run.
        script = None if is_collection(url) else self.observe(req)
        if script:
            return route.fulfill(body=script, content_type="application/javascript")
        return route.fulfill(status=204, headers={"Access-Control-Allow-Origin": ORIGIN})

    def local(self, route, path):
        req = route.request
        policy = self.snapshot["policy"]
        if self.baseline and path == "/":
            return route.fulfill(
                body=self.snapshot["home"],
                content_type="text/html",
                headers={
                    "Content-Security-Policy": policy,
                    "Referrer-Policy": self.snapshot["referrer"],
                },
            )
        if self.baseline and path == "/static/tracking.js":
            return route.fulfill(
                body=self.snapshot["tracking"], content_type="application/javascript"
            )
        if path == "/api/v1/cartogram/check-extensivity":
            return route.fulfill(json={})
        if path == "/api/v1/cartogram":
            if VALUE in req.post_data and "ProbeColumn" in req.post_data:
                self.uploads += 1
            if self.generation == "failure":
                return route.fulfill(
                    status=400,
                    json={"error": "ProbeError87"},
                    headers={"X-Generation-Stage": "generation"},
                )
            warnings = ["Synthetic result"] if self.generation == "warning" else []
            return route.fulfill(json={"mapDBKey": KEY, "warnings": warnings})
        if path == "/api/v1/getprogress":
            return route.fulfill(json={"percentage": 50})
        consent = req.method == "POST" and path == "/api/v1/consent"
        assets = ("/static/", "/analytics/", f"/view/key/{KEY}", f"/edit/key/{KEY}")
        pages = ("/", "/cookies", "/create", "/view/map/usa-home-demo/embed")
        if not consent and not (
            req.method == "GET" and (path in pages or path.startswith(assets))
        ):
            self.issues.add("unexpected same-site request")
            return route.abort()
        target = req.url.replace(f"/static/userdata/{KEY}/", f"/static/cartdata/{MAP}/")
        response = self.client.open(
            target,
            method=req.method,
            headers=req.all_headers(),
            data=req.post_data_buffer,
            follow_redirects=True,
        )
        with response:
            if response.status_code >= 400 and not self.baseline:
                self.issues.add(f"site status {response.status_code} on {path.split('/')[1]}")
            response.direct_passthrough = False
            headers = dict(response.headers)
            headers.setdefault("Referrer-Policy", self.snapshot["referrer"])
            extra = response.headers.get("Content-Security-Policy")
            if (
                re.fullmatch(r"/analytics/[a-z]+", path)
                and response.status_code == 200
                and (extra or "").startswith("default-src 'none';")
            ):
                policy = self.snapshot.get("frame_policy", policy)
            headers["Content-Security-Policy"] = policy + (", " + extra if extra else "")
            # Multiple Set-Cookie fields are significant when withdrawing consent.
            cookies = response.headers.getlist("Set-Cookie")
            if cookies:
                headers["Set-Cookie"] = "\n".join(cookies)
            return route.fulfill(
                status=response.status_code, headers=headers, body=response.data
            )

    def attach(self, browser):
        ctx = browser.new_context(
            service_workers="block", viewport={"width": 1440, "height": 1050}
        )
        ctx.set_default_timeout(12000)
        ctx.on("request", self.collection_started)
        ctx.on("requestfailed", self.collection_failed)
        ctx.route("**/*", self.route)
        ctx.add_init_script("""
            addEventListener("securitypolicyviolation", e => {
                let origin;
                try { origin = new URL(e.blockedURI).hostname; } catch { origin = 'inline'; }
                console.info("blocked-policy " + e.effectiveDirective + " " + origin);
            });
        """)
        ctx.on(
            "console",
            lambda m: self.issues.add(m.text) if m.text.startswith("blocked-policy ") else None,
        )
        ctx.on(
            "weberror",
            lambda e: self.issues.add("gatg typo" if "gatg" in str(e.error) else "page error"),
        )
        ctx.on("dialog", lambda d: d.accept())
        return ctx

    def collection_started(self, request):
        if is_collection(urlsplit(request.url)):
            self.observe(request)

    def collection_failed(self, request):
        if is_collection(urlsplit(request.url)):
            self.issues.add("collection request failed or was cancelled")


def cookies(ctx):
    return {
        c["name"]: c["value"] for c in ctx.cookies() if c["name"].startswith(("_ga", "_gid"))
    }


def visit(page, path):
    page.goto(ORIGIN + path + QUERY, referer="https://example.invalid/ProbeReferrer88")


def baseline(browser, snapshot, client):
    if not any(k.startswith("UA-") for k in snapshot["scripts"]):
        return
    for choice in ["Opt Out", "Accept"]:
        capture = Capture(snapshot, client, baseline=True)
        ctx = capture.attach(browser)
        page = ctx.new_page()
        visit(page, "/")
        page.wait_for_timeout(3000)
        before = (len(capture.requests), len(capture.events), len(cookies(ctx)))
        page.get_by_role("button", name=choice, exact=True).click()
        page.wait_for_timeout(3000)
        after = (
            len(capture.requests) - before[0],
            len(capture.events) - before[1],
            len(cookies(ctx)),
        )
        print(
            "Legacy homepage (requests, hits, cookies)",
            before,
            "before choice,",
            after,
            "after",
            choice,
        )
        for issue in sorted(capture.issues):
            print("  Legacy homepage", issue)
        ctx.close()


def generate(page, scenario):
    from playwright.sync_api import expect

    regions = (ROOT / f"internal/static/cartdata/{MAP}/data.csv").read_text().splitlines()[1:]
    csv = ["Region,ProbeColumn (units)"] + [
        row.split(",", 1)[0] + "," + str(int(VALUE) + i) for i, row in enumerate(regions)
    ]
    page.select_option("#mapSelect", MAP)
    expect(page.locator("#dtable-vis-7")).to_have_count(1)
    page.set_input_files(
        "#csvInput",
        {
            "name": "ProbeFilename.csv",
            "mimeType": "text/csv",
            "buffer": "\n".join(csv).encode(),
        },
    )
    page.select_option("#dtable-vis-7", "contiguous")
    with page.expect_response(lambda r: r.url.endswith("/api/v1/cartogram")) as response:
        page.click("#generateBtn")
    assert response.value.status == (400 if scenario == "failure" else 200)
    if scenario == "failure":
        expect(page.locator("#errorToast")).to_contain_text("ProbeError87")
    elif scenario == "warning":
        expect(page.locator("#view-result-btn")).to_be_visible()
    else:
        page.wait_for_url(f"**/view/key/{KEY}/preview")


def exercise(browser, snapshot, client):
    from playwright.sync_api import expect

    capture = Capture(snapshot, client)
    ctx = capture.attach(browser)
    page = ctx.new_page()
    frame = 'iframe[title="Analytics"]'
    totals = (0, 0)

    def verify(
        label,
        categories=(),
        *,
        downloads=(),
        outcomes=(),
        silent=False,
        wait=6200,
        pending_view=False,
    ):
        nonlocal totals
        # Include the tag's deferred batch and late duplicates, even if a hit came immediately.
        page.wait_for_timeout(wait)
        requests = capture.requests[totals[0] :]
        events = capture.events[totals[1] :]
        totals = len(capture.requests), len(capture.events)
        views = []
        formats = []
        stages = []

        def require(condition, issue):
            if not condition:
                capture.issues.add(f"{label} - {issue}")

        for event in events:
            location = event.get("dl", "")
            category = location.removeprefix(ORIGIN + "/")
            require(
                location == ORIGIN + "/" + category
                and category in {"home", "cookies", "preview", "shared", "create", "edit"},
                "page URL",
            )
            require(event.get("dt") == "go-cart.io | " + category, "title")
            name = event.get("en")
            if name == "page_view":
                views.append(category)
            elif name == "file_download":
                require(category == "preview", "download page")
                formats.append(event.get("ep.file_extension"))
            elif name == "map_generation":
                require(
                    category == "create" and event.get("ep.map_type") == MAP,
                    "generation page or map type",
                )
                stages.append(event.get("ep.outcome"))
            else:
                require(
                    name == "user_engagement",
                    "automatic scroll" if name == "scroll" else "unexpected event",
                )
        require(requests.count("tag") == len(categories), "tag count")
        # A quick withdrawal can cancel the one queued view. A duplicate,
        # incorrect category or any attempt during withdrawal is still a failure.
        if views or not pending_view:
            require(sorted(views) == sorted(categories), "page views")
        require(formats == list(downloads), "download formats")
        require(stages == list(outcomes), "generation outcomes")
        if silent:
            require(not requests, "unexpected measurement")
        print(
            f"{label}   tags {requests.count('tag')}, events {len(events)}, "
            f"cookies {len(cookies(ctx))}, views {views}, downloads {formats}, "
            f"outcomes {stages}, scrolls {sum(e.get('en') == 'scroll' for e in events)}"
        )

    visit(page, "/")
    page.evaluate("Tracking.download('svg')")
    verify("No choice", silent=True)
    assert not cookies(ctx)
    with page.expect_response("**/api/v1/consent"):
        page.get_by_role("button", name="Opt Out", exact=True).click()
    expect(page.locator("#cookie-consent")).to_be_hidden()
    page.reload()
    expect(page.locator("#cookie-consent")).to_have_count(0)
    page.evaluate("Tracking.download('csv')")
    verify("Opt out and return", silent=True)
    assert not cookies(ctx)
    visit(page, "/cookies")
    page.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#cookie-status")).to_contain_text("accepted")
    verify("Accept", ["cookies"])
    assert cookies(ctx)
    consent = (
        page.frame_locator(frame)
        .locator("body")
        .evaluate("() => dataLayer.find(a=>a[0]==='consent')[2]")
    )
    assert consent["analytics_storage"] == "granted" and all(
        consent[k] == "denied" for k in ("ad_storage", "ad_user_data", "ad_personalization")
    )

    # Test the normal save, a pending view, and a deliberately stalled save.
    for timing, delay in [("Settled", 6200), ("Quick", 650), ("Delayed save", 100)]:
        other = ctx.new_page()
        visit(other, "/")
        other.wait_for_function("""() => {
            const frame = document.querySelector('iframe[title="Analytics"]');
            return frame?.contentWindow.dataLayer?.some(
                args => args[0] === 'event' && args[1] === 'page_view'
            );
        }""")
        verify(timing + " second tab", ["home"], wait=delay, pending_view=timing != "Settled")
        assert all(tab.evaluate("scrollY === 0") for tab in (page, other))
        pending = []
        if timing == "Delayed save":
            page.route("**/api/v1/consent", pending.append, times=1)
        with page.expect_request("**/api/v1/consent"):
            page.get_by_role("button", name="Opt Out", exact=True).click()
        for tab in (page, other):
            expect(tab.locator(frame)).to_have_count(0)
        if timing == "Delayed save":
            assert len(pending) == 1
            # The server still sees track. A new document must also stay off.
            other.reload()
            expect(other.locator(frame)).to_have_count(0)
            verify("Withdrawal before the response", silent=True, wait=1200)
            capture.local(pending.pop(), "/api/v1/consent")
        expect(page.get_by_role("button", name="Accept", exact=True)).to_be_enabled()
        expect(page.locator("#cookie-status")).to_contain_text("opted out")
        verify(timing + " opt-out transition", silent=True, wait=500)
        for tab in (page, other):
            tab.evaluate("Tracking.download('json')")
        other.reload()
        verify(timing + " post-withdrawal actions and reload", silent=True)
        assert not cookies(ctx)
        other.close()
        page.get_by_role("button", name="Accept", exact=True).click()
        verify(timing + " reaccept", ["cookies"])
        assert cookies(ctx)

    visit(page, f"/view/key/{KEY}/preview")
    expect(page).to_have_title(re.compile(TITLE))
    page.locator('[id$="DownloadBtn"]').first.click()
    for name in ["CSV", "GeoJSON", "SVG"]:
        with page.expect_download():
            page.locator(".modal.show").get_by_text(name, exact=True).first.click()
    page.locator(".modal.show .btn-close").click()
    page.locator('a[href*="guides.go-cart.io"]').evaluate("""a=>{
        a.href='https://example.invalid/ProbeOutbound'; a.textContent='ProbeLinkLabel';
    }""")
    with page.expect_popup() as popup:
        page.get_by_text("ProbeLinkLabel").click()
    popup.value.close()
    verify(
        "Preview, downloads, and outbound link", ["preview"], downloads=["csv", "json", "svg"]
    )
    visit(page, f"/view/key/{KEY}")
    verify("Shared link", ["shared"])
    visit(page, f"/edit/key/{KEY}")
    verify("Edit", ["edit"])
    # A warning leaves the editor open. Ordinary success navigates away immediately.
    for scenario in ("warning", "redirect", "failure"):
        capture.generation = scenario
        visit(page, "/create")
        generate(page, scenario)
        verify(
            "Generation with " + scenario,
            ["create", "preview"] if scenario == "redirect" else ["create"],
            outcomes=["requested", "generation" if scenario == "failure" else "success"],
        )
    assert capture.uploads == 3, "Missing synthetic column or cell in the local requests"
    visit(page, f"/view/key/{KEY}/embed")
    expect(page.locator(frame)).to_have_count(0)
    verify("Embed", silent=True)
    ctx.close()
    if capture.issues:
        raise SystemExit("Review findings\n- " + "\n- ".join(sorted(capture.issues)))
    print("All proposed build checks passed")


def check(snapshot, regional=False):
    from datetime import UTC, datetime, timedelta
    from unittest.mock import patch
    from playwright.sync_api import sync_playwright

    sys.path.insert(0, str(ROOT / "internal"))
    os.environ["CARTOGRAM_DATABASE_URI"] = "sqlite://"
    os.environ["CARTOGRAM_GA_TRACKING_ID"] = snapshot["measurement"]
    os.environ.pop("POSTGRES_PASSWORD_FILE", None)
    os.environ.pop("FLASK_DEBUG", None)
    from carto import parser
    from database import db
    from models import CartogramEntry
    from views.tracking import REGIONAL_SOURCES
    from web import create_app

    if regional:
        snapshot["frame_policy"] = frame_proxy_policy(snapshot["policy"], REGIONAL_SOURCES)
        print("Using the regional Nginx policy for successful analytics frames only")
    app = create_app(dict(TESTING=True, RATELIMIT_ENABLED=False))
    with app.app_context():
        db.create_all()
        now = datetime.now(UTC)
        db.session.add(
            CartogramEntry(
                KEY,
                now,
                now - timedelta(days=365),
                MAP,
                TITLE,
                "pastel1",
                json.dumps({"Population (people)": "contiguous"}),
                json.dumps({"scheme": "blues", "step": 5, "type": "quantile", "spec": {}}),
            )
        )
        db.session.commit()
    client = app.test_client(use_cookies=False)
    parse = parser.parse_storage
    with sync_playwright() as pw, patch.object(
        parser,
        "parse_storage",
        lambda path, types: parse(
            f"static/cartdata/{MAP}/data.csv" if KEY in path else path, types
        ),
    ):
        # Defense in depth for requests missed by interception, including page unload.
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM_PATH"),
            proxy={"server": "http://127.0.0.1:1", "bypass": "<-loopback>"},
            args=["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-quic"],
        )
        print("Chromium", browser.version)
        baseline(browser, snapshot, client)
        exercise(browser, snapshot, client)
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["fetch", "check"])
    parser.add_argument(
        "--regional",
        action="store_true",
        help="Simulate the regional connect-src and img-src policy on the consented frame",
    )
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "fetch":
        fetch()
    else:
        if not SNAPSHOT.exists():
            parser.error("Run the fetch command first")
        if not __debug__:
            parser.error("Run without Python optimisation so assertions are active")
        snapshot = json.loads(SNAPSHOT.read_text())
        check(snapshot, regional=args.regional)


if __name__ == "__main__":
    main()
