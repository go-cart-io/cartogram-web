import os
import re
import shutil
from datetime import UTC, datetime, timedelta

import pytest
import settings
from carto import parser, project, retention
from database import db
from models import CartogramEntry
from utils import file_utils
from web import create_app


@pytest.fixture
def local(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "USE_DATABASE", True)
    monkeypatch.setattr(settings, "CARTOGRAM_GA_TRACKING_ID", "G-TEST123456")
    monkeypatch.setattr(
        file_utils, "get_safepath", lambda *parts: str(tmp_path.joinpath(*parts))
    )
    (tmp_path / "tmp").mkdir()
    app = create_app(
        dict(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://", RATELIMIT_ENABLED=False)
    )
    with app.app_context():
        db.create_all()
    return app, app.test_client()


def add(app, key, age, preview=True):
    created = datetime.now(UTC) - age
    accessed = retention.preview_access(created) if preview else created
    with app.app_context():
        db.session.add(
            CartogramEntry(key, created, accessed, "custom", "Private Title", "", "{}")
        )
        db.session.commit()


def accessed(app, key):
    with app.app_context():
        entry = CartogramEntry.query.filter_by(string_key=key).first()
        return entry.date_accessed if entry else None


@pytest.fixture
def save_map(local, tmp_path, monkeypatch):
    _, client = local
    (tmp_path / "static/userdata").mkdir(parents=True)
    work = tmp_path / "tmp/demo"
    work.mkdir()
    (work / "Input.json").write_text("{}")
    monkeypatch.setattr(
        parser, "parse_project", lambda data: ("custom", "demo", {}, "Region\nA", None)
    )
    monkeypatch.setattr(project, "generate", lambda *args, **kwargs: [])
    return lambda: client.post("/api/v1/cartogram", json={"persist": True})


def test_insert_failure_keeps_map_in_temporary_storage(
    local, save_map, tmp_path, monkeypatch
):
    app, _ = local

    def reject_insert():
        raise RuntimeError("Simulated database error")

    monkeypatch.setattr(db.session, "flush", reject_insert)
    result = save_map()
    assert result.status_code == 400
    assert result.headers["X-Generation-Stage"] == "storage"
    assert not accessed(app, "demo")
    assert not (tmp_path / "static/userdata/demo").exists()
    assert (tmp_path / "tmp/demo/data.csv").is_file()


def test_existing_folder_survives_failed_save_and_cleanup(local, save_map, tmp_path):
    app, client = local
    folder = tmp_path / "static/userdata/demo"
    folder.mkdir()
    (folder / "data.csv").write_text("original")
    assert save_map().status_code == 400
    assert not accessed(app, "demo")
    assert client.get("/cleanup").status_code == 200
    assert (folder / "data.csv").read_text() == "original"
    assert not (folder / "demo").exists()
    assert (tmp_path / "tmp/demo/data.csv").is_file()


@pytest.mark.parametrize("use_database", [True, False])
def test_save_map(local, save_map, tmp_path, monkeypatch, use_database):
    app, _ = local
    monkeypatch.setattr(settings, "USE_DATABASE", use_database)
    result = save_map()
    assert result.status_code == 200
    assert result.json["mapDBKey"] == "demo"
    assert bool(accessed(app, "demo")) == use_database
    folder = tmp_path / "static/userdata/demo"
    assert (folder / "data.csv").read_text() == "Region\nA"
    assert (folder / "Input.json").is_file()
    assert not (tmp_path / "tmp/demo").exists()


def test_preview_share_view_and_embed(local, monkeypatch, tmp_path):
    app, client = local
    monkeypatch.setattr(parser, "parse_storage", lambda *args: ({}, [], False))
    for key in ("preview", "share", "view", "embed"):
        add(app, key, timedelta(hours=25))
        (tmp_path / "static" / "userdata" / key).mkdir(parents=True)
    add(app, "young", timedelta(hours=23))
    add(app, "old", timedelta(days=367), preview=False)
    add(app, "retained", timedelta(days=365), preview=False)
    original = accessed(app, "preview")
    before = datetime.now(UTC).replace(tzinfo=None)
    assert client.get("/view/key/preview/preview").status_code == 200
    assert accessed(app, "preview") == original
    assert client.get("/view/key/view", follow_redirects=True).status_code == 200
    assert client.get("/view/key/embed/embed").status_code == 200
    monkeypatch.setattr(
        parser, "parse_storage", lambda *args: pytest.fail("Viewer loaded")
    )
    url = "/api/v1/cartogram/share"
    assert client.post(url, json={"mapDBKey": "share"}).status_code == 204
    assert client.post(url, json={"mapDBKey": "absent"}).status_code == 404
    assert client.post(url, json={}).status_code == 400
    assert client.get("/cleanup").status_code == 200
    assert not accessed(app, "preview") and not accessed(app, "old")
    assert not (tmp_path / "static/userdata/preview").exists()
    assert accessed(app, "young") and accessed(app, "retained")
    for key in ("share", "view", "embed"):
        assert accessed(app, key) >= before
        assert (tmp_path / "static/userdata" / key).exists()


def test_map_cleanup_failure_still_clears_old_tmp_files(local, tmp_path, monkeypatch):
    app, client = local
    add(app, "expired", timedelta(days=400), preview=False)
    folder = tmp_path / "static/userdata/expired"
    folder.mkdir(parents=True)
    old = tmp_path / "tmp/old.csv"
    recent = tmp_path / "tmp/recent.csv"
    old.touch()
    recent.touch()
    os.utime(old, (0, 0))

    def deny_removal(path):
        assert path == str(folder)
        raise PermissionError

    monkeypatch.setattr(shutil, "rmtree", deny_removal)
    assert client.get("/cleanup").status_code == 500
    assert accessed(app, "expired") and folder.exists()
    assert not old.exists()
    assert recent.exists()


def test_consent_gate_and_sanitized_page(local, monkeypatch):
    app, client = local
    url = "/analytics/shared"
    add(app, "PrivateKey", timedelta())
    monkeypatch.setattr(parser, "parse_storage", lambda *args: ({}, [], False))
    html = client.get(
        "/view/key/PrivateKey?by=PrivateVariable", follow_redirects=True
    ).text
    assert 'data-page="shared"' in html and "Private Title" in html
    assert "googletagmanager" not in html and 'id="cookie-consent"' in html
    assert client.get(url).status_code == 404
    assert client.post("/api/v1/consent", data={"consent": "yes"}).status_code == 200
    assert 'data-preference="track"' in client.get("/create").text
    response = client.get(url)
    assert response.status_code == 200
    assert response.cache_control.no_store
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert 'gtag("config", id' in response.text and "G-TEST123456" in response.text
    assert "Private" not in response.text and "file_name" not in response.text
    assert client.get(url + "?by=PrivateVariable").status_code == 404
    assert client.get("/analytics/PrivateKey").status_code == 404
    client.set_cookie("_ga_TEST123456", "old")
    assert client.post("/api/v1/consent", data={"consent": "no"}).status_code == 200
    assert client.get_cookie("_ga_TEST123456") is None
    assert client.get(url).status_code == 404
    assert 'data-preference="do_not_track"' in client.get("/cookies").text
    client.post("/api/v1/consent", data={"consent": "yes"})
    assert client.get(url).status_code == 200
    for invalid in ("", "UA-123456", "G-ab'c"):
        monkeypatch.setattr(settings, "CARTOGRAM_GA_TRACKING_ID", invalid)
        assert client.get(url).status_code == 404


@pytest.mark.parametrize("host", ["localhost", "go-cart.io", "www.go-cart.io"])
def test_withdrawal_only_expires_our_analytics_cookies(local, host):
    _, client = local
    expected = {"_ga", "_gid", "_gat", "_ga_TEST123456"}
    for name in expected | {"_ga_OTHER123", "unrelated"}:
        client.set_cookie(name, "old", domain=host)
    response = client.post(
        "/api/v1/consent", base_url=f"https://{host}", data={"consent": "no"}
    )
    assert response.status_code == 200
    deleted = [
        value
        for value in response.headers.getlist("Set-Cookie")
        if "Max-Age=0" in value
    ]
    assert all("Secure" in value and "Path=/" in value for value in deleted)
    assert {v.split("=")[0] for v in deleted if "Domain=" not in v} == expected
    domain_names = {v.split("=")[0] for v in deleted if "Domain=go-cart.io" in v}
    assert domain_names == (set() if host == "localhost" else expected)
    assert len(deleted) == len(expected) + len(domain_names)
    assert client.get_cookie("_ga_OTHER123", domain=host).value == "old"


def test_withdrawal_without_a_configured_stream(local, monkeypatch):
    _, client = local
    monkeypatch.setattr(settings, "CARTOGRAM_GA_TRACKING_ID", "")
    client.set_cookie("_ga", "old")
    client.set_cookie("_ga_OTHER123", "unrelated")
    response = client.post("/api/v1/consent", data={"consent": "no"})
    assert client.get_cookie("_ga") is None
    assert "_ga_OTHER123" not in str(response.headers)


def test_regional_csp_only_on_consented_frame(local):
    _, client = local
    sources = {"https://*.google-analytics.com", "https://*.analytics.google.com"}
    frame = "/analytics/home"
    for choice in (None, "do_not_track", "track"):
        if choice:
            client.set_cookie("tracking", choice)
        for path in ("/", "/cookies", "/create", frame + "?bad=1", "/analytics/unknown"):
            header = client.get(path).headers.get("Content-Security-Policy", "")
            assert all(source not in header for source in sources)
        response = client.get(frame)
        if choice != "track":
            assert response.status_code == 404
            assert "Content-Security-Policy" not in response.headers
            continue

        assert response.status_code == 200
        header = response.headers["Content-Security-Policy"]
        assert header.startswith("default-src 'none';")  # Nginx frame guard
        csp = response.content_security_policy
        assert csp.frame_ancestors == "'self'"
        assert set(csp.img_src.split()) == sources
        assert set(csp.connect_src.split()) == sources | {
            "https://analytics.google.com",
            "https://www.googletagmanager.com",
        }
        assert header.count("*") == 4
        nonce = re.search(r'<script nonce="([a-zA-Z0-9_-]+)">', response.text)[1]
        assert set(csp.script_src.split()) == {
            f"'nonce-{nonce}'",
            "https://www.googletagmanager.com",
        }
        assert nonce not in client.get(frame).text


@pytest.mark.parametrize("preference", [None, "track", "do_not_track"])
def test_public_app_has_no_study(local, preference):
    app, client = local
    if preference:
        client.set_cookie("tracking", preference)
    assert "studyDays" not in client.get("/create").text
    assert client.post("/study/enrol", json={"participate": True}).status_code == 404
    check = client.post(
        "/api/v1/cartogram/check-extensivity",
        json={
            "study": {"code": "forged"},
            "csv": "Region,Value\nA,3",
            "columns": ["Value"],
        },
    )
    assert check.json == {}
    assert "study" not in app.extensions


def test_analytics_frames_do_not_share_a_quota_across_pages(monkeypatch):
    monkeypatch.setattr(settings, "CARTOGRAM_GA_TRACKING_ID", "G-TEST123456")
    monkeypatch.setattr(settings, "CARTOGRAM_RATE_LIMIT", "1 per hour")
    app = create_app(
        dict(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite://",
            RATELIMIT_ENABLED=True,
            RATELIMIT_STORAGE_URI="memory://",
        )
    )
    client = app.test_client()
    client.set_cookie("tracking", "track")
    for i in range(101):
        page = "home" if i % 2 else "create"
        assert client.get(f"/analytics/{page}").status_code == 200

    # The generation limit and the server-side consent check still apply.
    assert client.post("/api/v1/cartogram", json={}).status_code == 400
    assert client.post("/api/v1/cartogram", json={}).status_code == 429
    assert client.post("/api/v1/consent", data={"consent": "no"}).status_code == 200
    assert client.get("/analytics/home").status_code == 404


def test_rate_limit_preserves_response_code(local, monkeypatch):
    from werkzeug.exceptions import TooManyRequests

    def limited(data):
        raise TooManyRequests("Private details")

    _, client = local
    monkeypatch.setattr(parser, "parse_project", limited)
    result = client.post("/api/v1/cartogram", json={})
    assert result.status_code == 429
    assert "Private" not in result.text
