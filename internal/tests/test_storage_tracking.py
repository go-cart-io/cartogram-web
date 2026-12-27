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
