"""Offline Playwright demonstration with the built app and actual suitability model.

Use the Flask test client for all site requests, serve bundled dependencies from
node_modules, and intercept analytics. No live service or external network needed.
"""

import csv
from datetime import datetime, UTC, timedelta
import json
import os
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
import settings
from carto import project, parser
from database import db
from models import CartogramEntry
from carto.storage import CartoStorage
from playwright.sync_api import expect, sync_playwright
from web import create_app

from .export import export
from .record import install
from .store import Store

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://localhost"
MAP = "conterminous_usa_by_state_since_1959"


def synthetic():
    regions = pd.read_csv(ROOT / "internal/static/cartdata" / MAP / "data.csv")[
        "Region"
    ]
    rng = np.random.default_rng(42)
    n = len(regions)
    area = np.exp(rng.uniform(3, 8, n))
    return (
        pd.DataFrame(
            {
                "Region": regions,
                "Geographic Area (km2)": area,
                "Population": area * np.exp(rng.uniform(1, 6, n)),
                "Rate (percent)": rng.uniform(1, 2, n),
                "Index": rng.uniform(10, 20, n),
                "Total": area * rng.uniform(1, 2, n),
            }
        )
        .to_csv(index=False)
        .encode()
    )


def read(folder, table):
    with (folder / (table + ".csv")).open() as f:
        return list(csv.DictReader(f))


def replay(directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, exist_ok=False)
    store = Store(directory)
    settings.CARTOGRAM_GA_TRACKING_ID = "G-TEST123456"
    settings.USE_DATABASE = True
    app = create_app(
        dict(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://", RATELIMIT_ENABLED=False)
    )
    with app.app_context():
        db.create_all()
        now = datetime.now(UTC)
        db.session.add(
            CartogramEntry(
                "PrivateKey",
                now,
                now - timedelta(days=365),
                MAP,
                "SecretTitle",
                "pastel1",
                json.dumps({"Population (people)": "contiguous"}),
            )
        )
        db.session.commit()
    install(app, store)
    client = app.test_client(use_cookies=False)
    cdn = {}
    packages = json.loads((ROOT / "frontend/cdn-packages.json").read_text())
    for pkg in packages:
        cdn[pkg["name"]] = ROOT / "frontend/node_modules" / pkg["name"] / pkg["path"]
    tags, errors, checks, shares = [], [], [], []

    def route_request(route):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname == "cdn.jsdelivr.net":
            for name, path in cdn.items():
                if url.path.startswith("/npm/" + name + "@"):
                    return route.fulfill(
                        path=path, content_type="application/javascript"
                    )
        if url.hostname == "www.googletagmanager.com":
            tags.append((req.url, req.headers.get("referer")))
            return route.fulfill(
                body="/* intercepted */", content_type="application/javascript"
            )
        if url.hostname != "localhost":
            return route.fulfill(status=204)
        if url.path.endswith("check-extensivity"):
            checks.append(req.post_data_json)
        if url.path.endswith("/share"):
            shares.append(req.post_data_json)
        path = req.url.replace(
            "/static/userdata/PrivateKey/", "/static/cartdata/" + MAP + "/"
        )
        response = client.open(
            path,
            method=req.method,
            headers=req.all_headers(),
            data=req.post_data_buffer,
        )
        if response.status_code >= 400:
            errors.append((response.status_code, url.path))
        response.direct_passthrough = False
        route.fulfill(
            status=response.status_code,
            headers=dict(response.headers),
            body=response.data,
        )
        response.close()

    with sync_playwright() as pw, patch.object(
        CartoStorage, "save_tmp", lambda *a: None
    ), patch.object(CartoStorage, "persist", lambda *a: None), patch.object(
        CartoStorage, "standardize_tmp_input", lambda *a: "synthetic"
    ), patch.object(
        project, "generate", lambda *a, **k: ["Synthetic generation stub"]
    ):
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        page = browser.new_page(viewport={"width": 1440, "height": 1050})
        page.set_default_timeout(10000)
        page.route("**/*", route_request)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("dialog", lambda dialog: dialog.accept())
        button = lambda name: page.get_by_role("button", name=name, exact=True)

        page.goto(ORIGIN + "/?by=PrivateVariable")
        assert not tags
        button("Accept").click()
        frame = page.frame_locator('iframe[title="Analytics"]')
        expect(frame.locator("head script[src]")).to_have_count(1)
        page.evaluate("""() => {
            document.title = 'SecretTitle'
            Tracking.download('json')
            Tracking.download('/static/userdata/PrivateKey/PrivateVariable.json')
            Tracking.generation('PrivateKey', 'generation')
            Tracking.generation('world', 'SecretError')
        }""")
        commands = frame.locator("body").evaluate(
            "() => dataLayer.map(args => [...args])"
        )
        assert commands[0][0:2] == ["consent", "default"]
        # A tag can initialize on "js" before it processes "config".
        assert commands[1][0] == "set"
        assert commands[2][0] == "js"
        assert commands[3][0:2] == ["config", "G-TEST123456"]
        defaults = commands[1][1]
        assert defaults == commands[3][2]
        assert defaults["send_page_view"] is False
        assert defaults["page_location"] == "https://go-cart.io/home"
        assert defaults["page_referrer"] == ""
        assert defaults["allow_google_signals"] is False
        assert defaults["allow_ad_personalization_signals"] is False
        assert commands[4:] == [
            ["event", "page_view"],
            ["event", "file_download", {"file_extension": "json"}],
            [
                "event",
                "map_generation",
                {"map_type": "custom", "outcome": "generation"},
            ],
        ]
        assert all(
            word not in json.dumps(commands, default=str)
            for word in ("Private", "Secret")
        )
        page.goto(ORIGIN + "/cookies")
        expect(frame.locator("head script[src]")).to_have_count(1)
        button("Opt Out").click()
        expect(page.locator("#cookie-status")).to_contain_text("opted out")
        expect(page.locator("iframe")).to_have_count(0)
        page.reload()
        expect(page.locator("#cookie-status")).to_contain_text("opted out")
        assert len(tags) == 2 and all(ref is None for _, ref in tags)
        button("Accept").click()
        expect(frame.locator("head script[src]")).to_have_count(1)

        page.goto(ORIGIN + "/view")
        page.click("#shareBtn")
        expect(page.locator("#shareModal")).to_be_visible()
        assert not shares
        parse_storage = parser.parse_storage
        with patch.object(
            parser,
            "parse_storage",
            lambda path, types: parse_storage(
                "static/cartdata/" + MAP + "/data.csv", types
            ),
        ):
            page.goto(ORIGIN + "/view/key/PrivateKey/preview?by=PrivateVariable")
        with page.expect_response(lambda r: r.url.endswith("/share")) as shared:
            page.click("#shareBtn")
        assert shared.value.status == 204 and shares == [{"mapDBKey": "PrivateKey"}]
        assert page.url.endswith("/preview?by=PrivateVariable")
        expect(page.locator("#shareModal")).to_be_visible()
        expect(frame.locator("head script[src]")).to_have_count(1)
        assert not frame.locator("a").count()
        page.locator("#shareModal .btn-close").click()
        page.locator('[id$="DownloadBtn"]').first.click()
        with page.expect_download():
            page.locator("a[download]").filter(has_text="CSV").first.click()
        commands = frame.locator("body").evaluate(
            "() => dataLayer.map(args => [...args])"
        )
        assert commands[-1] == ["event", "file_download", {"file_extension": "csv"}]
        assert commands[1][1] == commands[3][2]
        assert commands[3][2]["page_location"] == "https://go-cart.io/preview"
        assert not any(
            w in json.dumps(commands, default=str)
            for w in ("Private", "Secret", "Population")
        )

        def prepare(choice):
            page.goto(ORIGIN + "/create")
            page.select_option("#mapSelect", MAP)
            expect(page.locator("#dtable-vis-7")).to_have_count(1)
            page.set_input_files(
                "#csvInput",
                {
                    "name": "PrivateFile.csv",
                    "mimeType": "text/csv",
                    "buffer": synthetic(),
                },
            )
            for i, style in enumerate(
                ["none", "contiguous", "contiguous", "noncontiguous"], 7
            ):
                page.select_option("#dtable-vis-" + str(i), style)
            if choice:
                button(choice).click()
                if choice == "Join demo":
                    expect(page.locator("fieldset code")).to_be_visible()
            page.click("#generateBtn")
            expect(page.locator(".sense-btn")).to_have_count(2)

        for choice in [None, "No thanks"]:
            prepare(choice)
            assert "study" not in checks[-1]
            button("Skip — Make Cartogram Anyway").click()
            expect(page.locator("#view-result-btn")).to_be_visible()
        with store.open() as connection:
            assert (
                connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
            )

        prepare("Join demo")
        page.locator(".sense-btn").first.click()
        page.locator(".sense-btn").last.click()
        expect(page.locator(".sense-check-map svg path").first).to_be_visible()
        button("Try a choropleth instead").click()
        button("Skip — Make Cartogram Anyway").click()
        expect(page.locator("#view-result-btn")).to_be_visible()
        measured = frame.locator("body").evaluate(
            "() => dataLayer.filter(args => args[0] === 'event').map(args => [...args])"
        )
        assert measured == [
            ["event", "page_view"],
            ["event", "map_generation", {"map_type": MAP, "outcome": "requested"}],
            ["event", "map_generation", {"map_type": MAP, "outcome": "success"}],
        ]

        prepare("Join demo")
        button("Back to data").click()
        before = len(checks)
        for i in [8, 9, 10]:
            page.select_option("#dtable-vis-" + str(i), "choropleth")
        page.click("#generateBtn")
        expect(page.locator("#view-result-btn")).to_be_visible()
        assert len(checks) == before

        prepare("Join demo")
        with page.expect_response(
            lambda r: r.url.endswith("/study/event")
            and r.request.post_data_json["event"]["kind"] == "back"
        ):
            button("Back to data").click()
        browser.close()
        assert not errors, errors

    folder = directory / "export"
    counts = export(store, folder)
    assert counts["cases"] == 3 and counts["attempts"] == 2
    assert counts["versions"] == 3
    assert counts["evidence"] == 49 * 9
    cases = read(folder, "cases")
    events = read(folder, "events")
    attempts = read(folder, "attempts")
    first = [e for e in events if e["case"] == cases[0]["case"]]
    assert [e["kind"] for e in first] == [
        "warning",
        "merge",
        "answer_merge",
        "total",
        "answer_total",
        "recommendation",
        "choose",
        "warning",
        "merge",
        "skip",
    ]
    assert [e["choice"] for e in first if e["choice"]] == [
        "sum",
        "average",
        "choropleth",
        "cartogram",
    ]
    assert first[1]["a"] and first[1]["b"] and len(json.loads(first[1]["pair"])) == 2
    assert first[3]["count"] and first[3]["sum"] and first[3]["average"]
    assert first[5]["pie"] == "True"
    assert (
        attempts[0]["case"] == cases[0]["case"]
        and attempts[0]["vis"] == cases[0]["vis"]
    )
    assert attempts[1]["case"] == cases[1]["case"]
    assert set(json.loads(attempts[1]["vis"]).values()) == {"choropleth"}
    assert events[-1]["kind"] == "back"
    assert not any("PrivateFile" in f.read_text() for f in folder.glob("*.csv"))
    print(counts)
    print("Synthetic database bytes", store.path.stat().st_size)
    print("Export bytes", sum(f.stat().st_size for f in folder.glob("*.csv")))
