"""Only the standalone demo launcher installs these hooks. Never serialize a request wholesale."""

import math
import re
import sqlite3
import uuid
from io import StringIO

import handlers
import pandas as pd
from carto.extensivity import (
    CHECKER_VERSION,
    DEFAULT_DELTA,
    _find_area_col,
    population_columns,
)
from flask import abort, g, jsonify, request
from utils.format_utils import label_to_name_unit

from .store import DAYS

ROUTES = {
    "api.cartogram_check_extensivity": "screening",
    "api.cartogram_gen": "generation",
}
INTERFACE = "sense-check-1"
VIS_TYPES = {"contiguous", "noncontiguous", "choropleth"}
PALETTES = set(
    """custom accent category10 category20 category20b category20c dark2 paired pastel1
pastel2 set1 set2 set3 tableau10 tableau20 observable10 blues greens greys oranges purples reds
bluegreen bluepurple greenblue orangered purpleblue purplebluegreen purplered redpurple yellowgreen
yelloworangebrown yelloworangered yellowgreenblue viridis magma inferno plasma cividis turbo
tealblues teals browns warmgreys goldgreen goldorange goldred
blueorange brownbluegreen purplegreen pinkyellowgreen purpleorange redblue redgrey redyellowblue
redyellowgreen spectral""".split()
)


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def snapshot(csv, meta):
    """Match the checker's CSV columns. Preserve region codes like 001 and NA."""
    table = pd.read_csv(StringIO(csv), dtype=str, keep_default_na=False)
    area = _find_area_col(table)
    populations = population_columns(table.columns)
    population = populations[0] if populations else None
    vis = {k: v for k, v in meta["vis"].items() if v in VIS_TYPES}
    labels = sorted(set(vis) | {c for c in (area, population) if c})
    regions = table["Region"].tolist()
    data = {
        "map": meta["map"] if handlers.has_handler(meta["map"]) else "custom",
        "map_version": meta["mapVersion"],
        "regions": regions,
        "region_map": table["RegionMap"].tolist() if "RegionMap" in table else regions,
        "area": area,
        "population": population,
        "population_candidates": len(populations),
        "units": {c: label_to_name_unit(c)["unit"] for c in labels},
        "values": {
            c: [number(v) for v in table[c]] if c in table else [None] * len(table)
            for c in labels
        },
    }
    if not re.fullmatch("[0-9a-f]{64}", data["map_version"]):
        raise ValueError("Invalid map version")
    settings = meta["settings"]
    context = {
        "vis": vis,
        "checker": CHECKER_VERSION,
        "interface": INTERFACE,
        "source": [
            s for s in ("sample", "project", "upload", "edit") if s in meta["source"]
        ],
        "settings": {
            "advanced": settings.get("advanced") is True,
            "insets": settings.get("insets") is True,
            "steps": number(settings.get("steps")),
            "scale": (
                settings.get("scale")
                if settings.get("scale") in ("linear", "quantile", "quantize")
                else None
            ),
            **{
                key: settings.get(key) if settings.get(key) in PALETTES else None
                for key in ("cartogram", "choropleth")
            },
        },
    }
    return data, context


def start(store, meta, csv, kind):
    action = str(uuid.UUID(meta["id"], version=4))
    if action != meta["id"]:
        raise ValueError("Invalid action")
    data, context = snapshot(csv, meta)
    linked = meta.get("case") if kind == "generation" else None
    store.start(meta["code"], action, kind, linked, data, context)
    return action, kind, context["vis"]


def finish(store, action, failure=None, report=None):
    action_id, kind, vis = action
    if kind == "generation":
        result = {"outcome": "failed" if failure else "success", "reason_code": failure}
    else:
        result = {}
        for label, style in vis.items():
            if style == "choropleth":
                result[label] = {"outcome": "not_screened", "reason_code": "choropleth"}
            elif report and label in report:
                result[label] = report[label]
            else:
                result[label] = {
                    "outcome": "failed",
                    "reason_code": failure or "request",
                    "threshold": 1.0 - DEFAULT_DELTA,
                }
    store.finish(action_id, result)


def clean_boundary(features, regions):
    # No feature properties, file names, CRS metadata, or other uploaded attributes.
    def coordinates(value, depth):
        if not isinstance(value, list):
            raise ValueError()
        if depth:
            return [coordinates(v, depth - 1) for v in value]
        if len(value) < 2 or not all(
            type(v) in (int, float) and math.isfinite(v) for v in value[:2]
        ):
            raise ValueError()
        return value[:2]

    result = []
    for feature in features:
        kind = feature["type"]
        if kind not in ("Polygon", "MultiPolygon") or feature["region"] not in regions:
            raise ValueError()
        result.append(
            {
                "region": feature["region"],
                "type": kind,
                "coordinates": coordinates(
                    feature["coordinates"], 2 if kind == "Polygon" else 3
                ),
            }
        )
    return result


def display_event(raw, data, result):
    label = raw["variable"]
    if result.get(label, {}).get("extensivity_violated") is not True:
        raise ValueError("Unknown warning")
    kind = raw["kind"]
    event = {"variable": label, "kind": kind}
    geometry = None
    if kind in ("merge", "total"):
        for field in (
            ("sum", "average", "a", "b") if kind == "merge" else ("sum", "average")
        ):
            # Only formatted numbers. Unit and question wording come from the versioned inputs/UI.
            value = raw[field]
            if not re.fullmatch(
                r"[\d.,'’\s\u066b\u066c\u061c\u200e\u200f-]{1,60}[KMB]?", value
            ):
                raise ValueError("Invalid number")
            event[field] = value
        if kind == "merge":
            pair = raw["pair"]
            if len(pair) != 2 or any(region not in data["regions"] for region in pair):
                raise ValueError()
            event["pair"] = pair
            if data["map"] == "custom" and raw.get("geometry"):
                geometry = clean_boundary(
                    raw["geometry"], set(data["region_map"]) | set(data["regions"])
                )
        else:
            count = raw["count"]
            if type(count) is not int or count < 0 or count > len(data["regions"]):
                raise ValueError()
            event["count"] = count
    elif kind in ("answer_merge", "answer_total", "choose", "skip"):
        allowed = (
            ("sum", "average")
            if kind.startswith("answer_")
            else ("choropleth", "cartogram")
        )
        if raw["choice"] not in allowed:
            raise ValueError()
        event["choice"] = raw["choice"]
    elif kind == "recommendation":
        event["pie"] = raw["pie"] is True
    elif kind not in ("warning", "no_pair", "continue", "back"):
        raise ValueError("Unknown event")
    return event, geometry


def install(app, store):
    app.config["STUDY_DEMO_DAYS"] = DAYS

    @app.before_request
    def prepare():
        if request.host.split(":")[0] not in ("localhost", "127.0.0.1") or (
            request.origin and request.origin != request.host_url.rstrip("/")
        ):
            abort(403)
        if request.endpoint not in ROUTES or request.method != "POST":
            return
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not body.get("study"):
            return
        try:
            g.study_action = start(
                store, body["study"], body["csv"], ROUTES[request.endpoint]
            )
            g.screening_report = {}
        except Exception:
            # Malformed metadata, withdrawal, or storage failure must never block map-making.
            app.logger.warning("Synthetic study input was not recorded")

    @app.after_request
    def complete(response):
        if "study_action" in g:
            try:
                failure = (
                    g.get("generation_stage", "request")
                    if response.status_code >= 400
                    else None
                )
                finish(store, g.study_action, failure, g.screening_report)
            except Exception:
                app.logger.warning("Synthetic study outcome was not recorded")
        return response

    @app.post("/study/<operation>")
    def study(operation):
        body = request.get_json()
        try:
            if operation == "enrol" and body.get("participate") is True:
                response = jsonify(code=store.enrol())
                response.cache_control.no_store = True
                return response
            if operation == "withdraw":
                store.withdraw(body["code"])
            elif operation == "event":
                store.event(
                    body["code"],
                    body["case"],
                    lambda data, result: display_event(body["event"], data, result),
                )
            elif operation == "failure":
                # A failed request may never have reached Flask. Do not duplicate one that did.
                if body["kind"] not in ROUTES.values() or body["cause"] not in (
                    "network",
                    "timeout",
                    "rate_limit",
                    "request",
                ):
                    raise ValueError()
                try:
                    action = start(store, body["study"], body["csv"], body["kind"])
                except sqlite3.IntegrityError:
                    return "", 204
                finish(store, action, body["cause"])
            else:
                abort(404)
        except (ValueError, KeyError, TypeError):
            return "", 400
        return "", 204
