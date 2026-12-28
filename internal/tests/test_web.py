import json
import time
from zipfile import ZIP_DEFLATED, ZipFile

import geopandas
import pytest
from utils import file_utils


def test_cartogram_post(client):
    testdata = {
        "title": "",
        "handler": "singaporeRe",
        "scheme": "pastel1",
        "values": {
            "fields": [
                {"key": "0", "label": "Region"},
                {"key": "1", "label": "RegionLabel"},
                {"key": "2", "label": "Color"},
                {"key": "3", "label": "Geographic Area (sq. km)"},
                {"key": "4", "label": "Population (people)"},
                {
                    "key": "5",
                    "label": "Number of Landed Properties (Landed Properties)",
                },
            ],
            "items": {
                "1": ["CENTRAL REGION", "CR", "#1b9e77", 133.0, 922580.0, 84950],
                "2": ["EAST REGION", "ER", "#e7298a", 93.0, 685940.0, 58390],
                "3": ["NORTH REGION", "NR", "#d95f02", 135.0, 582330.0, 10990],
                "4": ["NORTH-EAST REGION", "NER", "#7570b3", 104.0, 930860.0, 76100],
                "5": ["WEST REGION", "WR", "#66a61e", 201.0, 922540.0, 20960],
            },
        },
        "mapDBKey": time.time(),
        "visTypes": json.dumps({"Population (people)": "contiguous"}),
        "persist": "true",
    }

    response = client.post("/api/v1/cartogram", json=testdata)
    print(response.data)
    assert response.status_code == 200


def test_cartogram_post_world(client):
    with open(file_utils.get_safepath("static/cartdata/world/data.csv"), "r") as file:
        csv_string = file.read()

    testdata = {
        "title": "",
        "handler": "world",
        "scheme": "pastel1",
        "csv": csv_string,
        "mapDBKey": time.time(),
        "visTypes": json.dumps({"Population (people)": "contiguous"}),
        "persist": "true",
    }

    response = client.post("/api/v1/cartogram", json=testdata)
    print(response.data)
    assert response.status_code == 200


@pytest.mark.parametrize("boundary_format", ["geojson", "shapefile"])
def test_cartogram_post_inset(client, test_data_dir, tmp_path, boundary_format):
    key = time.time()

    csv_file = test_data_dir / "usa_by_state_since_1959.csv"
    boundary = test_data_dir / "usa_by_state_since_1959_region.geojson"
    if boundary_format == "shapefile":
        features = geopandas.read_file(boundary)[["Region", "geometry"]]
        features.to_file(tmp_path / "states.shp", driver="ESRI Shapefile")
        boundary = tmp_path / "boundary.zip"
        with ZipFile(boundary, "w", ZIP_DEFLATED) as archive:
            for part in tmp_path.glob("states.*"):
                archive.write(part, part.name)

    with open(str(csv_file), "r") as file:
        csv_string = file.read()

    with boundary.open("rb") as file:
        data = {"file": (file, boundary.name)}
        response = client.post(
            f"/api/v1/cartogram/preprocess/{key}",
            data=data,
            content_type="multipart/form-data",
        )
    assert response.status_code == 200
    assert "Region" in response.json["unique"]

    testdata = {
        "title": "",
        "handler": "custom",
        "scheme": "pastel1",
        "csv": csv_string,
        "mapDBKey": key,
        "visTypes": json.dumps({"Population (million people)": "contiguous"}),
        "persist": "true",
    }

    response = client.post("/api/v1/cartogram", json=testdata)
    print(response.data)
    assert response.status_code == 200
