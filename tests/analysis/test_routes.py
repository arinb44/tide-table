"""Modelled sea routes: over the lanes of config/lanes.toml, past the right straits, and never over land."""

import json
import math
import shutil
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from pipeline import config, store
from pipeline.analysis import places, routes
from pipeline.config import load_commodities, load_ports
from pipeline.connectors import Observation
from pipeline.connectors.portwatch import CHOKEPOINTS
from pipeline.db import ROOT

IMPORTERS = sorted({code for commodity in load_commodities() for code in commodity.importers})


@pytest.mark.parametrize("exporter, importer, passes, avoids", [
    ("SAU", "JPN", ["Strait of Hormuz", "Malacca Strait"], ["Suez Canal"]),
    ("CHL", "CHN", [], ["Strait of Hormuz", "Malacca Strait", "Panama Canal"]),
    ("QAT", "ITA", ["Strait of Hormuz", "Bab el-Mandeb Strait", "Suez Canal"], ["Cape of Good Hope"]),
    ("BRA", "CHN", ["Cape of Good Hope"], ["Suez Canal", "Panama Canal"]),
    ("RUS", "BRA", ["Bosporus Strait", "Gibraltar Strait"], []),
])
def test_known_routes(exporter, importer, passes, avoids):
    found = routes.route(exporter, importer)
    assert [name for name in found.chokepoints if name in passes] == passes  # in this order
    assert not set(found.chokepoints) & set(avoids)


def test_crude_oil_from_america_to_asia_rounds_the_cape():
    assert "Panama Canal" in routes.route("USA", "KOR", "lng").chokepoints
    crude = routes.route("USA", "KOR", "crude_oil").chokepoints
    assert "Cape of Good Hope" in crude and not {"Panama Canal", "Suez Canal"} & set(crude)
    assert "Suez Canal" in routes.route("SAU", "ITA", "crude_oil").chokepoints
    assert "Suez Canal" not in routes.route("SAU", "USA", "crude_oil").chokepoints


def test_goods_leave_from_where_they_are_made():
    for exporter, importer, commodity, leaves in [("BRA", "CHN", "copper_ore", "Vila do Conde"), ("RUS", "BRA", "urea", "Primorsk"), ("IDN", "CHN", "cobalt", "Morowali")]:
        assert routes.route(exporter, importer, commodity).leaves == leaves


def test_goods_without_a_sea_voyage_are_not_drawn():
    assert routes.route("CAN", "USA") is None and routes.note("CAN", "USA").startswith("Not by sea")
    assert routes.route("MNG", "CHN") is None and routes.route("KAZ", "CHN") is None
    assert routes.route("RUS", "CHN", "crude_oil") and "pipeline" in routes.note("RUS", "CHN", "crude_oil")
    assert routes.route("COD", "CHN", "cobalt").leaves == "Dar es Salaam" and "through Zambia" in routes.note("COD", "CHN", "cobalt")
    assert routes.route("COD", "CHN", "crude_oil").leaves == "Banana" and routes.note("COD", "CHN", "crude_oil") == ""


def test_every_pair_has_a_route_or_a_reason():
    lanes = routes.lanes()  # raises if a lane, a coast or a country names something that does not exist
    assert set(IMPORTERS) <= lanes["countries"].keys()
    used = {passed for *_, passed in (edge for edge in lanes["edges"] if len(edge) == 3)}
    assert used <= CHOKEPOINTS.keys()
    for commodity in [None, *(commodity.id for commodity in load_commodities())]:
        for exporter in [*lanes["countries"], "XYZ"]:
            for importer in IMPORTERS:
                if exporter != importer and routes.route(exporter, importer, commodity) is None:
                    assert routes.note(exporter, importer, commodity).startswith(("Not by sea: ", "No route: ")), (exporter, importer)


def test_a_mistake_in_the_lanes_is_an_error(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    text = (ROOT / "config" / "lanes.toml").read_text()
    (tmp_path / "config" / "lanes.toml").write_text(text.replace('"oman_gulf", "Strait of Hormuz"', '"oman_gulf", "Hormuz"'))
    monkeypatch.setattr(routes, "ROOT", tmp_path)
    routes.lanes.cache_clear()
    with pytest.raises(ValueError, match="Hormuz"):
        routes.lanes()
    monkeypatch.undo()
    routes.lanes.cache_clear()


def test_a_line_over_the_date_line_is_cut_there():
    assert routes.split([(10, 170), (20, -170)]) == [[(10, 170), (15, 180)], [(15, -180), (20, -170)]]
    assert routes.split([(10, -170), (20, 170)]) == [[(10, -170), (15, -180)], [(15, 180), (20, 170)]]
    for piece in routes.split(routes.route("CHL", "CHN").points):
        assert all(abs(one[1] - other[1]) < 60 for one, other in zip(piece, piece[1:]))


def test_no_lane_crosses_land():
    """Every tenth of a degree. The outline is coarse, so a point may lie up to 0.45 degrees (1 pixel) inland; canals are land."""
    land = json.loads((ROOT / "src" / "pipeline" / "dashboard" / "land.geojson").read_text())
    shapes = [feature["geometry"] for feature in land["features"]]
    rings = [ring for shape in shapes for area in ([shape["coordinates"]] if shape["type"] == "Polygon" else shape["coordinates"]) for ring in area]
    sides = np.array([[*one[:2], *other[:2]] for ring in rings for one, other in zip(ring, ring[1:])]).T
    x1, y1, x2, y2 = sides

    def depth(lat: float, lon: float) -> float:
        """Degrees from the shore, 0 at sea."""
        crossed = (y1 > lat) != (y2 > lat)
        if np.count_nonzero(lon < (x2[crossed] - x1[crossed]) * (lat - y1[crossed]) / (y2[crossed] - y1[crossed]) + x1[crossed]) % 2 == 0:
            return 0
        narrow = math.cos(math.radians(lat))
        ax, ay, dx, dy = (x1 - lon) * narrow, y1 - lat, (x2 - x1) * narrow, y2 - y1
        along = np.clip(-(ax * dx + ay * dy) / np.maximum(dx * dx + dy * dy, 1e-12), 0, 1)
        return float(np.hypot(ax + along * dx, ay + along * dy).min())

    assert depth(48, 100) > 5 and depth(0, -30) == 0  # Mongolia, the Atlantic
    lanes = routes.lanes()
    points = lanes["waypoints"]
    lines = [(one, other, points[one], points[other]) for one, other, *passed in lanes["edges"] if passed not in (["Suez Canal"], ["Panama Canal"])]
    lines += [(name, near, spot[:2], points[near]) for name, spot in lanes["coasts"].items() for near in spot[2:]]
    bad = {}
    for one, other, start, end in lines:
        for (lat, lon), (to_lat, to_lon) in routes.split([tuple(start), tuple(end)]) if abs(start[1] - end[1]) > 180 else [(start, end)]:
            steps = np.linspace(0, 1, 2 + int(10 * math.hypot(to_lat - lat, to_lon - lon)))
            deepest = max(depth(lat + (to_lat - lat) * step, lon + (to_lon - lon) * step) for step in steps)
            if deepest > 0.45:
                bad[one, other] = round(deepest, 2)
    assert bad == {}


# trade


def table(*rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["exporter", "importer", "year", "tonnes", "usd"])


def test_the_year_shown_is_the_newest_that_most_importers_have():
    lithium = next(commodity for commodity in load_commodities() if commodity.id == "lithium")  # 5 importers
    rows = [("CHL", importer, 2024, 1.0, 1.0) for importer in lithium.importers] + [("CHL", "USA", 2025, 1.0, 1.0)]
    by_year = routes.reported(table(*rows), lithium)
    assert list(by_year) == [2025, 2024] and by_year[2025] == ["USA"]
    assert routes.best_year(by_year, lithium) == 2024
    assert routes.best_year({2025: ["USA"], 2024: ["CHN", "KOR"]}, lithium) == 2024


def test_tonnes_per_chokepoint():
    rows = routes.flows(table(("SAU", "JPN", 2024, 5.0, 1.0), ("QAT", "IND", 2024, 7.0, 1.0), ("CAN", "USA", 2024, 9.0, 1.0),
                              ("SAU", "IND", 2024, None, 1.0), ("SAU", "JPN", 2023, 100.0, 1.0)), "crude_oil", 2024)
    assert rows["exporter"].tolist() == ["CAN", "QAT", "SAU"]
    passed = routes.through(rows)
    assert passed["Strait of Hormuz"] == 12 and passed["Malacca Strait"] == 5
    assert routes.flows(table(), "crude_oil", 2024).empty and routes.through(rows.head(0)).empty


def test_trade_is_read_from_the_database(conn):
    store.save(conn, "comtrade", [Observation("imports_dap_usd", "MAR>IND", date(2024, 12, 31), date(2025, 5, 1), 8.0),
                                  Observation("imports_dap_tonnes", "SAU>IND", date(2024, 12, 31), date(2025, 5, 1), 3.0)])
    found = routes.trade(conn, "dap").set_index("exporter")
    assert found.loc["SAU", "tonnes"] == 3 and pd.isna(found.loc["MAR", "tonnes"]) and found.loc["MAR", "year"] == 2024
    assert routes.trade(conn, "urea").empty


# cargo


def test_cargo_adds_harbours_up_and_compares_with_a_year_ago(conn, tmp_path, monkeypatch):
    end = date(2025, 11, 30)
    port = [Observation(f"{way}_{ship}_tonnes", name, day, day + timedelta(days=11), tonnes * (2 if (end - day).days < 28 else 1) * (3 if way == "exports" else 1))
            for name in ("port1188", "port2027", "port9999") for day in (end - timedelta(days=n) for n in range(400))
            for way in ("imports", "exports") for ship, tonnes in (("tanker", 30.0), ("dry_bulk", 70.0), ("non_tanker", 70.0), ("total", 100.0))]
    store.save(conn, "portwatch_ports", port)
    now = routes.cargo_now(conn).set_index("place")
    assert list(now.index) == ["Shanghai"]  # port9999 is not followed
    shanghai = now.loc["Shanghai"]
    assert (shanghai["in_total"], shanghai["out_tanker"], shanghai["tonnes"], shanghai["change"], shanghai["main"]) == (400, 360, 1600, 1.0, "dry_bulk")
    assert shanghai["as_of"] == pd.Timestamp(end)

    # A port added to the settings appears by itself.
    shutil.copytree(ROOT / "config", tmp_path / "config")
    file = tmp_path / "config" / "ports.toml"
    file.write_text(file.read_text().replace("[coordinates]", '[[port]]\nid = "port9999"\nname = "New"\ncountry = "Cuba"\nreason = "A test."\n\n[coordinates]\nport9999 = [23.1, -82.3]'))
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(places, "ROOT", tmp_path)
    monkeypatch.setattr(config, "MOST_PORTS", 46)
    assert len(load_ports()) == 46
    assert routes.cargo_now(conn).set_index("place").loc["New", ["country", "lat", "tonnes"]].tolist() == ["Cuba", 23.1, 800]

    # Without coordinates it still has its numbers, only no point.
    file.write_text(file.read_text().replace("port9999 = [23.1, -82.3]", ""))
    assert routes.cargo_now(conn).set_index("place").loc["New", ["lat", "tonnes"]].isna().tolist() == [True, False]


def test_too_few_days_give_a_place_without_a_number(conn):
    store.save(conn, "portwatch", [Observation("trade_volume_total_tonnes", "Suez Canal", date(2025, 11, 1), date(2025, 11, 10), 5.0)])
    only = routes.cargo_now(conn).iloc[0]
    assert only["place"] == "Suez Canal" and pd.isna(only["tonnes"]) and only["main"] is None
    conn.execute("TRUNCATE observations, series CASCADE")
    assert routes.cargo_now(conn).empty
