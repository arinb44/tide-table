"""The whole analysis on a small database."""

import json
from datetime import date, timedelta

import pandas as pd
import pytest

from pipeline import store
from pipeline.analysis import lead_lag, places, read
from pipeline.config import load_ports
from pipeline.connectors import Observation
from pipeline.connectors.portwatch import CHOKEPOINTS

from made_up import fill


def test_an_empty_database_gives_an_empty_report(conn):
    report = lead_lag.report(conn)
    assert report["tests"] == [] and report["summary"] == [] and report["notes"]


def test_the_report_is_plain_data(conn):
    fill(conn)
    report = json.loads(json.dumps(lead_lag.report(conn), allow_nan=False))
    assert {row["mode"] for row in report["summary"]} == {"strict", "exploratory"}
    for test in report["tests"]:
        assert test["samples"] >= 0 and test["first_date"] <= test["last_date"]
        if test["samples"] < report["settings"]["minimum_samples"]:
            assert test["correlation"] is None and test["p_corrected"] is None
        elif test["p_value"] is not None:
            assert test["p_value"] <= test["p_corrected"] <= 1
    strict = [test for test in report["tests"] if test["mode"] == "strict" and "ports" in test["signal"]]
    assert strict and min(test["first_date"] for test in strict) >= "2023-11-15"


def test_data_that_became_public_later_changes_no_earlier_sample(conn):
    """The end-to-end look-ahead test: every source gets wild revisions, published on one day."""
    fill(conn)
    _, before = lead_lag.lead_lag(conn)
    published = date(2025, 6, 2)
    for source, metric in (("portwatch_ports", "port_calls_container"), ("portwatch", "transits_total"),
                           ("wikipedia", "page_views"), ("census", "ecommerce_sales_quarter_sa_usd")):
        old = conn.execute("SELECT entity, observed_date FROM observations_as_of(%s, %s, %s)", [source, metric, published - timedelta(1)]).fetchall()
        store.save(conn, source, [Observation(metric, entity, day, published, 7.0 + day.toordinal() % 90) for entity, day in old])
    _, after = lead_lag.lead_lag(conn)
    strict = [table[(table["mode"] == "strict") & (table["date"] < pd.Timestamp(published))] for table in (before, after)]
    columns = ["signal", "ticker", "horizon", "date", "change", "excess_return"]
    assert len(strict[0]) > 500
    pd.testing.assert_frame_equal(strict[0][columns].reset_index(drop=True), strict[1][columns].reset_index(drop=True))
    late = [table[(table["mode"] == "strict") & (table["date"] >= pd.Timestamp(published))]["change"].sum() for table in (before, after)]
    assert late[0] != pytest.approx(late[1])


def test_reading_versions_and_the_newest_one(conn):
    day = date(2024, 3, 1)
    store.save(conn, "yahoo", [Observation("m", "A", day, day, 1.0), Observation("m", "A", day, date(2024, 4, 1), 2.0)])
    assert read.versions(conn, "yahoo", "m", ["A"])["value"].tolist() == [1, 2]
    newest = read.latest(conn, "yahoo", "m", ["A"])
    assert newest["value"].tolist() == [2] and newest["available_date"].tolist() == [pd.Timestamp("2024-04-01")]
    assert read.freshness(conn)["observed_date"].tolist() == [pd.Timestamp(day)]


def test_places():
    everywhere = {port.id for port in load_ports()} | set(CHOKEPOINTS)
    assert set(places.coordinates()) == everywhere == set(places.place_names())
    exposure = places.exposure()
    assert "Shanghai (Yangshan)" not in set(exposure["place"])
    assert not exposure.duplicated(["ticker", "place", "url", "evidence"]).any()


def test_days_with_known_data_problems_are_left_out():
    rows = [("port664", "2022-05-12"), ("port664", "2022-05-13"), ("port1201", "2024-05-01"), ("port664", "2024-05-01"),
            ("Bosporus Strait", "2024-05-01"), ("Malacca Strait", "2021-10-01"), ("Malacca Strait", "2022-01-01"),
            ("Strait of Hormuz", "2026-05-01")]
    frame = pd.DataFrame(rows, columns=["entity", "observed_date"]).astype({"observed_date": "datetime64[s]"})
    assert places.drop_bad_days(frame).index.tolist() == [1, 3, 6, 7]
