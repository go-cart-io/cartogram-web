"""Run with PYTHONPATH=internal from the repository root."""

import csv
import json
import time

import numpy as np
import pandas as pd
import pytest
import settings
from carto import extensivity, project
from carto.storage import CartoStorage
from errors import CartoError
from utils import file_utils
from web import create_app

from .export import export
from .record import install
from .store import Store, identifier

RATE = "Rate (percent)"
CHECK = "/api/v1/cartogram/check-extensivity"


def inputs():
    rng = np.random.default_rng(42)
    area = np.exp(rng.uniform(3, 8, 40))
    return pd.DataFrame(
        {
            "Region": [f"{i:03d}" for i in range(40)],
            "Geographic Area (km2)": area,
            "Population": area * np.exp(rng.uniform(1, 6, 40)),
            RATE: rng.uniform(1, 2, 40),
            "Total": area * rng.uniform(1, 2, 40),
            "SecretNotes": "FreeText",
        }
    )


def request_data(code, frame=None, vis=None, case=None):
    if vis is None:
        vis = {RATE: "contiguous", "Total": "noncontiguous"}
    return {
        "csv": (inputs() if frame is None else frame).to_csv(index=False),
        "columns": [c for c, style in vis.items() if style != "choropleth"],
        "visTypes": json.dumps(vis),
        "mapDBKey": "PrivateKey",
        "handler": "world",
        "title": "SecretTitle",
        "editedFrom": "/static/userdata/PrivateKey/Input.json",
        "study": dict(
            id=identifier(),
            case=case,
            code=code,
            map="world",
            mapVersion="a" * 64,
            source=["project", "edit"],
            vis=vis,
            settings={"spec": "SecretSpec", "scale": "quantile", "steps": 4},
        ),
    }


def read(folder, table):
    with (folder / (table + ".csv")).open() as f:
        return list(csv.DictReader(f))


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "USE_DATABASE", False)
    monkeypatch.setattr(settings, "CARTOGRAM_GA_TRACKING_ID", "")
    app = create_app({"TESTING": True, "RATELIMIT_ENABLED": False})
    store = Store(tmp_path / "private")
    install(app, store)
    client = app.test_client()
    code = client.post("/study/enrol", json={"participate": True}).json["code"]
    return client, store, code


def test_decisions_missing_ambiguous_failed_and_no_generation(
    demo, tmp_path, monkeypatch
):
    client, store, code = demo
    data = inputs()
    data["Population alternate"] = 2
    body = request_data(
        code,
        data,
        {
            RATE: "contiguous",
            "Total": "noncontiguous",
            "Population": "contiguous",
            "Colour": "choropleth",
        },
    )
    response = client.post(CHECK, json=body)
    assert response.json[RATE]["extensivity_violated"] is True
    assert response.json["Total"]["extensivity_violated"] is False
    assert set(response.json) == {RATE, "Total"}
    assert response.json == extensivity.check_extensivity_csv(
        body["csv"], body["columns"]
    )
    client.post(CHECK, json=request_data(code, inputs().drop(columns="Population")))
    client.post(CHECK, json=request_data(code, inputs().iloc[:8]))
    original = extensivity.fit_gam_gamma_log

    def partial(x, z, y, k):
        if k == 4:
            raise RuntimeError("Secret failure")
        return original(x, z, y, k)

    monkeypatch.setattr(extensivity, "fit_gam_gamma_log", partial)
    client.post(CHECK, json=request_data(code))
    monkeypatch.setattr(
        extensivity, "fit_gam_gamma_log", lambda *a: {"converged": False}
    )
    client.post(CHECK, json=request_data(code))
    failure = request_data(code)
    assert (
        client.post(
            "/study/failure", json=dict(kind="screening", cause="network", **failure)
        ).status_code
        == 204
    )
    folder = tmp_path / "export"
    counts = export(store, folder)
    assert counts["attempts"] == 0 and counts["cases"] == 6
    version_id = read(folder, "cases")[0]["version"]
    version = next(v for v in read(folder, "versions") if v["version"] == version_id)
    assert (
        version["population"] == "Population"
        and version["population_candidates"] == "2"
    )
    assert "alternate" not in version["values"]
    assert json.loads(version["regions"])[0] == "000"
    variables = read(folder, "variables")
    assert {v["outcome"] for v in variables} == {
        "completed",
        "failed",
        "unable",
        "not_screened",
    }
    assert {v["reason_code"] for v in variables} >= {
        "missing_population",
        "predictor",
        "choropleth",
        "abstain:too_few_regions_n8_min10",
        "fit_failed",
        "network",
    }
    rates = [v for v in variables if v["variable"] == RATE]
    assert rates[0]["usable"] == "40" and rates[0]["threshold"] == "0.8"
    assert rates[0]["extensivity_violated"] == "True" and rates[0]["k"]
    assert rates[2]["usable"] == "8"
    assert json.loads(rates[3]["failed_fits"]) == [[4, "exception"]]
    assert len(json.loads(rates[4]["failed_fits"])) == 3
    assert rates[5]["outcome"] == "failed"
    for path in folder.glob("*.csv"):
        for private in (code, "Secret", "FreeText", "PrivateKey", "SecretSpec"):
            assert private not in path.read_text()
    assert not {
        "case",
        "session",
        "outcome",
        "extensivity_violated",
        "choice",
        "vis",
    }.intersection(read(folder, "assessment")[0])
    assert counts["assessment"] == counts["variables"] == counts["assessment_key"]
    blind = next(
        row["assessment_id"]
        for row in read(folder, "assessment_key")
        if row["case"] == rates[0]["case"] and row["variable"] == RATE
    )
    evidence = [
        row for row in read(folder, "evidence") if row["assessment_id"] == blind
    ]
    assert len(evidence) == 40 and evidence[0]["region_label"] == "000"
    assert float(evidence[0]["observed"]) == data.loc[0, RATE]
    assert not {"case", "session", "outcome", "choice", "vis"}.intersection(evidence[0])


def test_revisions_back_switch_retries_and_generation_failures(
    demo, tmp_path, monkeypatch
):
    client, store, code = demo
    monkeypatch.setattr(CartoStorage, "save_tmp", lambda *args: None)
    monkeypatch.setattr(
        CartoStorage, "standardize_tmp_input", lambda *args: "synthetic"
    )
    for _ in range(2):
        client.post(CHECK, json=request_data(code))
    data = inputs()
    data.loc[0, RATE] = 2
    changed = request_data(code, data)
    client.post(CHECK, json=changed)
    case = changed["study"]["id"]
    event = {"kind": "back", "variable": RATE, "private": "Secret"}
    assert (
        client.post(
            "/study/event", json=dict(code=code, case=case, event=event)
        ).status_code
        == 204
    )
    assert (
        client.post(
            "/study/event", json=dict(code=store.enrol(), case=case, event=event)
        ).status_code
        == 400
    )
    data = data.iloc[1:]

    def fail(*args, **kwargs):
        raise CartoError("Secret error", log=False)

    monkeypatch.setattr(project, "generate", fail)
    for expected in [400, 200]:
        body = request_data(code, data, {RATE: "choropleth"}, case)
        response = client.post("/api/v1/cartogram", json=body)
        assert response.status_code == expected
        monkeypatch.setattr(project, "generate", lambda *a, **k: [])
    folder = tmp_path / "out"
    counts = export(store, folder)
    assert counts["cases"] == 3 and counts["versions"] == 3
    assert [
        v["occurrence"] for v in read(folder, "variables") if v["variable"] == RATE
    ] == ["first", "retry", "revision"]
    assert [
        v["occurrence"] for v in read(folder, "variables") if v["variable"] == "Total"
    ] == ["first", "retry", "retry"]
    attempts = read(folder, "attempts")
    assert [a["outcome"] for a in attempts] == ["failed", "success"]
    assert attempts[0]["reason_code"] == "generation"
    assert all(
        a["case"] == case and json.loads(a["vis"]) == {RATE: "choropleth"}
        for a in attempts
    )
    assert read(folder, "events")[0]["kind"] == "back"
    assert {v["change"] for v in read(folder, "changes")} == {
        "value",
        "region",
        "variable",
        "visualization",
    }


def test_withdraw_expire_and_cleanup(demo, tmp_path, monkeypatch):
    client, store, code = demo
    monkeypatch.setattr(file_utils, "get_safepath", lambda *p: str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    assert client.get("/study/export").status_code == 405
    assert client.post("/study/export", json={}).status_code == 404
    assert (
        client.post(
            "/study/enrol",
            json={"participate": True},
            headers={"Origin": "https://example.org"},
        ).status_code
        == 403
    )
    assert client.post("/study/enrol", json={"participate": False}).status_code == 404
    body = request_data(code)
    body["study"]["map"] = "custom"
    client.post(CHECK, json=body)
    event = dict(
        kind="merge",
        variable=RATE,
        pair=["000", "001"],
        a="1",
        b="2",
        sum="3",
        average="1.5",
        geometry=[
            dict(
                region="000",
                type="Polygon",
                coordinates=[[[1, 2], [3, 4], [5, 6], [1, 2]]],
                properties={"secret": "PrivateKey"},
            )
        ],
    )
    assert (
        client.post(
            "/study/event", json=dict(code=code, case=body["study"]["id"], event=event)
        ).status_code
        == 204
    )
    assert client.get("/cleanup").status_code == 200
    assert store.purge() == 0
    with store.open() as db:
        assert (
            "PrivateKey" not in db.execute("SELECT data FROM boundaries").fetchone()[0]
        )
    assert client.post("/study/withdraw", json={"code": code}).status_code == 204
    assert client.post(CHECK, json=body).status_code == 200
    with store.open() as db:
        for table in ("sessions", "versions", "boundaries", "actions", "events"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    client.post(CHECK, json=request_data(store.enrol()))
    with store.open() as db:
        db.execute("UPDATE sessions SET expires=?", (time.time() - 1,))
    assert export(store, tmp_path / "expired")["cases"] == 0
    assert store.purge() == 1
    with store.open() as db:
        assert db.execute("SELECT count(*) FROM versions").fetchone()[0] == 0


def test_generation_without_screening_and_foreign_case(demo, tmp_path):
    client, store, code = demo
    other = request_data(store.enrol())
    client.post(CHECK, json=other)
    # A transport failure may be the only report of an attempted request.
    for case in (None, other["study"]["id"]):
        body = request_data(code, vis={RATE: "choropleth"}, case=case)
        for _ in range(2):
            assert (
                client.post(
                    "/study/failure",
                    json={
                        "kind": "generation",
                        "csv": body["csv"],
                        "study": body["study"],
                        "cause": "timeout",
                    },
                ).status_code
                == 204
            )
    folder = tmp_path / "out"
    assert export(store, folder)["attempts"] == 2
    assert all(
        not a["case"] and a["reason_code"] == "timeout"
        for a in read(folder, "attempts")
    )
