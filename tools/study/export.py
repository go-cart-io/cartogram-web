"""Private, linked CSVs and a separately shareable blind assessment sheet."""

import csv
import json
import time
from pathlib import Path

from .store import encode, identifier

COMMON = "session order case version test source settings vis checker interface"
TABLES = {
    "cases": COMMON,
    "attempts": COMMON + " attempt outcome reason_code",
    "versions": "session version map regions area population values map_version region_map population_candidates units boundary",
    "variables": "case variable occurrence outcome reason_code usable threshold extensivity_violated k gamma_max gamma_hat se_gamma failed_fits",
    "events": "case sequence variable kind pair a b sum average count choice pie",
    "changes": "session order before_version version change variable region before after",
    "assessment": "assessment_id map variable unit area population assessment reasons sources",
    "evidence": "assessment_id region_label variable observed area_value population_value",
    "assessment_key": "assessment_id case variable",
}
FIELDS = {
    "session": "Random code for one opted-in maker page. Groups revisions within that session.",
    "order": "Request order within the session, across screenings and attempts.",
    "case": "Random screening ID. On attempts, most recent related check, possibly before edits. Blank if none.",
    "version": "Session-local ID of the actual inputs, independent of style or retry.",
    "test": "Always true in this synthetic demonstration. Exclude from any live analysis.",
    "source": "Input history flags. Sample or existing project, upload, and/or in-maker edit.",
    "settings": "Cartogram and choropleth palettes, scale, steps, advanced, and inset flags for interpreting the display. Excludes free-form specs.",
    "vis": "Selected label to style. On attempts this is the final request after choices, skips, or edits.",
    "checker": "Statistical rule version for reproducibility.",
    "interface": "Question and formatting version for interpreting the recorded display.",
    "attempt": "Unique request ID, including retries and failures.",
    "outcome": "Completed, not_screened (outside scope), unable (unusable inputs), or failed for checks. Success or failed for attempts. Unknown if no result arrived.",
    "reason_code": "Reason for skipping or failing, or fit_ok. Never the text of an exception.",
    "map": "Built-in map identifier or custom. Geographic context for assessment.",
    "map_version": "Digest of the projected shapes and region labels to distinguish boundary versions.",
    "regions": "Ordered region labels for aligning all value vectors. A blank label denotes a dropped row.",
    "region_map": "Original region identifiers for tracing renames and exclusions.",
    "population_candidates": "Count matching the population heuristic. More than one indicates ambiguity.",
    "area": "Area column used as a predictor, including unit if present.",
    "population": "First matching population column used by the checker, including unit if present.",
    "units": "Available units for selected variables and predictors. Empty if unspecified.",
    "values": "Region-aligned numeric vectors by label. Null for unusable or missing cells.",
    "boundary": "Only for a custom question map. Projected polygons by region for redisplaying it.",
    "variable": "Selected column label including any available unit. Matches the input vectors.",
    "unit": "Unit supplied for the variable under assessment.",
    "region_label": "Region displayed to the assessor, in input order. Blank for a dropped region.",
    "observed": "Selected value under review in this region. Blank if missing or unusable.",
    "area_value": "Matching area for geographic context. See assessment for the column and unit.",
    "population_value": "Matching population for context. See assessment for the column and unit.",
    "occurrence": "First for this label, revision if its inputs differ from its last screening, otherwise retry.",
    "usable": "Rows with positive finite values in all three columns. Blank when unavailable.",
    "threshold": "Flag when the maximum upper bound is strictly below this value.",
    "extensivity_violated": "True for flagged, false for unflagged. Blank for checks without a decision.",
    "k": "Spline dimension of the fit that determined the decision.",
    "gamma_max": "Largest one-sided upper bound among usable fits.",
    "gamma_hat": "Estimated log-area coefficient of the selected fit.",
    "se_gamma": "Standard error of the selected coefficient.",
    "failed_fits": "Pairs of spline dimension and failure category, including partial failures.",
    "sequence": "Event order within the case. Gaps or absent events do not prove abandonment.",
    "kind": "Warning, merge or total question, answer_merge, answer_total, recommendation, choose, skip, back, no_pair, or continue. Only displayed prompts are recorded.",
    "pair": "Regions A and B in display order for the merge question.",
    "a": "Formatted value displayed for A. Append the variable unit.",
    "b": "Formatted value displayed for B. Append the variable unit.",
    "sum": "Formatted sum option in the current question, with an approximate sign and the variable unit in the UI.",
    "average": "Formatted average option in the current question, with an approximate sign and the variable unit in the UI.",
    "count": "Region count shown in the whole-map question.",
    "choice": "Answer (sum or average) or style (cartogram or choropleth). Only answer_total=average prompts a recommendation. Skip applies to all flagged variables.",
    "pie": "Whether a pie slice was rendered alongside the recommendation.",
    "before_version": "Immediately preceding input version in this session.",
    "change": "Region, variable, value, map, or visualization difference between consecutive requests.",
    "region": "Original region key locating a difference.",
    "before": "Previous value or label. Blank when added or missing.",
    "after": "New value or label. Blank when removed or missing.",
    "assessment_id": "Random blind review ID for joining only after independent coding.",
    "assessment": "Reviewer enters extensive, non-extensive, or uncertain.",
    "reasons": "Reviewer's rationale for the classification.",
    "sources": "Reviewer's supporting evidence or references.",
}


def compare(old, new, old_vis, new_vis):
    # Use original region identifiers, not row offsets. Renames remain visible.
    def difference(change, before, after, region=None, variable=None):
        return dict(
            change=change, before=before, after=after, region=region, variable=variable
        )

    if old["map_version"] != new["map_version"]:
        yield difference("map", old["map_version"], new["map_version"])
    a = dict(zip(old["region_map"], old["regions"]))
    b = dict(zip(new["region_map"], new["regions"]))
    for region in sorted(a.keys() | b.keys()):
        if a.get(region) != b.get(region):
            yield difference("region", a.get(region), b.get(region), region)
    for name in sorted(old_vis.keys() | new_vis.keys()):
        if old_vis.get(name) != new_vis.get(name):
            kind = (
                "visualization" if name in old_vis and name in new_vis else "variable"
            )
            yield difference(kind, old_vis.get(name), new_vis.get(name), variable=name)
    for name in sorted(old["values"].keys() & new["values"].keys()):
        before = dict(zip(old["region_map"], old["values"][name]))
        after = dict(zip(new["region_map"], new["values"][name]))
        for region in sorted(before.keys() & after.keys()):
            if before[region] != after[region]:
                yield difference("value", before[region], after[region], region, name)


def variable_inputs(data, variable):
    labels = [variable, data["area"], data["population"]]
    return (
        data["map"],
        data["map_version"],
        data["regions"],
        data["region_map"],
        [(k, data["values"][k]) for k in labels if k],
    )


def cell(value):
    if isinstance(value, (list, dict)):
        return encode(value)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write(folder, name, columns, rows):
    with (folder / (name + ".csv")).open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=columns.split())
        writer.writeheader()
        for row in rows:
            writer.writerow({k: cell(v) for k, v in row.items()})


def export(store, folder):
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    tables = {name: [] for name in TABLES}
    with store.open() as db:
        db.execute("BEGIN")
        for (session,) in db.execute(
            "SELECT id FROM sessions WHERE expires>? ORDER BY rowid", (time.time(),)
        ):
            versions = {}
            for row in db.execute(
                """SELECT v.id, v.data, b.data AS boundary FROM versions v
                LEFT JOIN boundaries b ON b.version=v.id WHERE v.session=?""",
                (session,),
            ):
                data = versions[row["id"]] = json.loads(row["data"])
                tables["versions"].append(
                    dict(
                        session=session,
                        version=row["id"],
                        boundary=row["boundary"],
                        **data
                    )
                )
            previous = {}
            last = None
            for order, row in enumerate(
                db.execute(
                    "SELECT * FROM actions WHERE session=? ORDER BY rowid", (session,)
                ),
                1,
            ):
                context = json.loads(row["context"])
                result = json.loads(row["result"] or "{}")
                version = row["version"]
                data = versions[version]
                common = dict(
                    session=session, order=order, version=version, test=True, **context
                )
                if last:
                    for change in compare(
                        versions[last[0]], data, last[1], context["vis"]
                    ):
                        tables["changes"].append(
                            dict(
                                session=session,
                                order=order,
                                before_version=last[0],
                                version=version,
                                **change
                            )
                        )
                last = version, context["vis"]
                if row["kind"] == "generation":
                    tables["attempts"].append(
                        dict(
                            **common,
                            attempt=row["id"],
                            case=row["linked_case"],
                            **(result or {"outcome": "unknown"})
                        )
                    )
                    continue
                case = row["id"]
                tables["cases"].append(dict(case=case, **common))
                for label in context["vis"]:
                    signature = variable_inputs(data, label)
                    occurrence = (
                        "first"
                        if label not in previous
                        else "retry" if previous[label] == signature else "revision"
                    )
                    previous[label] = signature
                    tables["variables"].append(
                        dict(
                            case=case,
                            variable=label,
                            occurrence=occurrence,
                            **result.get(label, {"outcome": "unknown"})
                        )
                    )
                    blind = identifier()
                    tables["assessment_key"].append(
                        dict(case=case, variable=label, assessment_id=blind)
                    )
                    tables["assessment"].append(
                        dict(
                            assessment_id=blind,
                            variable=label,
                            unit=data["units"][label],
                            map=data["map"],
                            area=data["area"],
                            population=data["population"],
                        )
                    )
                    for index, region in enumerate(data["regions"]):
                        tables["evidence"].append(
                            dict(
                                assessment_id=blind,
                                region_label=region,
                                variable=label,
                                observed=data["values"][label][index],
                                area_value=(
                                    data["values"][data["area"]][index]
                                    if data["area"]
                                    else None
                                ),
                                population_value=(
                                    data["values"][data["population"]][index]
                                    if data["population"]
                                    else None
                                ),
                            )
                        )
                for seq, (event,) in enumerate(
                    db.execute(
                        "SELECT data FROM events WHERE screening=? ORDER BY rowid",
                        (case,),
                    ),
                    1,
                ):
                    tables["events"].append(
                        dict(case=case, sequence=seq, **json.loads(event))
                    )

    # Opaque random IDs align both sheets without disclosing session or request order.
    for name in ("assessment", "evidence"):
        tables[name].sort(key=lambda row: row["assessment_id"])
    for name, columns in TABLES.items():
        write(folder, name, columns, tables[name])
    write(
        folder,
        "dictionary",
        "table field purpose",
        (
            dict(table=name, field=field, purpose=FIELDS[field])
            for name, columns in TABLES.items()
            for field in columns.split()
        ),
    )
    return {name: len(rows) for name, rows in tables.items()}
