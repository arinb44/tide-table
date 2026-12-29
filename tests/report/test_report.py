"""The report's words follow its results: planted leads, no leads, too little data, no data."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from pipeline import cli, connectors, report, store
from pipeline.analysis import explore, lead_lag, places
from pipeline.connectors import Observation

from made_up import fill

TODAY = date(2026, 1, 1)


def planted(monkeypatch, *leads: tuple[str, bool], samples: int = 80):
    """Replace the samples behind the tests. `leads` are (mode, whether it holds in the hold-out)."""
    rng = np.random.default_rng(1)
    points = []
    for mode in ("strict", "exploratory"):
        for number in range(12):
            change, noise = rng.normal(size=samples), rng.normal(size=samples)
            held = np.arange(samples) >= samples * 0.75
            lead = dict(leads).get(mode) if number == 0 else None
            follows = np.zeros(samples) if lead is None else np.where(held, 5 if lead else 0, 5)
            points.append(pd.DataFrame({
                "mode": mode, "signal": "Made-up signal", "ticker": f"T{number}", "horizon": 5,
                "date": pd.date_range("2024-01-01", periods=samples), "change": change,
                "excess_return": noise + follows * change, "held_out": held,
            }))
    points = pd.concat(points, ignore_index=True)
    monkeypatch.setattr(lead_lag, "lead_lag", lambda conn: (lead_lag.evaluate(points), points))


@pytest.fixture
def some_data(conn):
    store.save(conn, "yahoo", [Observation("close_usd", "SPY", TODAY, TODAY, 1.0)])
    return conn


def answers(text: str) -> dict[str, str]:
    lines = text.split("## The answer")[1].split("\n## ")[0].splitlines()
    return {line.split()[1].strip('*').lower(): line for line in lines if " tests:** " in line}


def test_no_lead_is_said_plainly_and_nothing_is_promoted(some_data, monkeypatch):
    planted(monkeypatch)
    text = report.render(some_data, TODAY)
    for mode, line in answers(text).items():
        assert "no lead was found that stands out from chance, in 12 tests" in line, mode
        assert "does not show that there is no lead" in line
    assert text.count("none is a finding or a near miss") == 2
    assert "| Left after the correction | 0 |" in text
    assert "still stood out" not in text


def test_a_strict_lead_that_holds_up_is_reported_with_its_caution(some_data, monkeypatch):
    planted(monkeypatch, ("strict", True))
    text = report.render(some_data, TODAY)
    found = answers(text)["strict"]
    assert "1 of 12 tests still stood out" in found and "Made-up signal, T0, 5 trading days" in found
    assert "1 of them held up" in found and "It is not proof" in found and "no lead was found" not in found
    assert "no lead was found" in answers(text)["exploratory"]
    assert text.count("none is a finding or a near miss") == 1
    assert "The 1 with a corrected p-value below 0.05 passed" in text


def test_a_strict_lead_that_fails_later_says_so(some_data, monkeypatch):
    planted(monkeypatch, ("strict", False))
    found = answers(report.render(some_data, TODAY))["strict"]
    assert lead_lag.FAILED in found and "0 of them held up" in found


def test_an_exploratory_lead_is_never_evidence(some_data, monkeypatch):
    planted(monkeypatch, ("exploratory", True))
    lines = answers(report.render(some_data, TODAY))
    assert "1 of 12 tests still stood out" in lines["exploratory"] and "This is not evidence of a lead" in lines["exploratory"]
    assert "no lead was found" in lines["strict"]


def test_too_few_samples_is_not_the_same_as_no_lead(some_data, monkeypatch):
    planted(monkeypatch, ("strict", True), samples=20)
    text = report.render(some_data, TODAY)
    for line in answers(text).values():
        assert "no test was run. All 12 planned tests had fewer than 20 samples" in line
    assert "no lead was found" not in text and "no test had enough samples" in text


def test_an_empty_database_gets_a_message_and_the_commands(conn, tmp_path, capsys):
    path = tmp_path / "new folder" / "report.md"
    cli.main(["report", "--output", str(path)])
    assert capsys.readouterr().out == f"wrote {path}\n"
    text = path.read_text()
    assert "The database is empty, so nothing was tested." in text and "uv run pipeline ingest --all" in text

    path.write_text("an earlier report")
    with pytest.raises(SystemExit, match="was left as it is"):
        cli.main(["report", "--output", str(path)])
    assert path.read_text() == "an earlier report"


def test_ship_data_without_prices(conn):
    fill(conn)
    conn.execute("DELETE FROM observations USING series WHERE id = series_id AND source = 'yahoo'")
    text = report.render(conn, TODAY)
    assert all("no test was possible" in line for line in answers(text).values())
    assert "| All ships |" in text


def test_the_numbers_are_those_of_the_analysis(conn):
    fill(conn)
    text = report.render(conn, TODAY)
    results = lead_lag.report(conn)
    for row in results["summary"]:
        section = text.split(f"## {row['mode'].capitalize()} result")[1].split("\n## ")[0]
        for label, key in (("Planned", "planned"), ("Computed", "tested"), ("Left after the correction", "found_after_correction")):
            assert f"| {label} | {row[key]} |" in section
        best = min((test for test in results["tests"] if test["mode"] == row["mode"] and test["p_value"] is not None), key=lambda test: test["p_value"])
        assert f"| {best['signal']} | {best['ticker']} | {best['horizon_days']} | {best['samples']} | {best['correlation']:+.2f} |" in section
    for test in results["tests"]:  # the formula turned around agrees with the test itself
        if test["p_value"] is not None:
            assert (abs(test["correlation"]) > report.smallest_visible(test["samples"], 0.05)) == (test["p_value"] < 0.05)
    now = explore.traffic_now(explore.ship_counts(conn, list(places.place_names()), "total"))
    slowed = int((now["state"] == explore.SLOWED).sum())
    assert f"{slowed} of {len(now)} places have slowed" in text
    stored = conn.execute("SELECT count(*) FROM observations").fetchone()[0]
    assert f"In total {stored:,} observations" in text


def test_a_failed_load_is_named(some_data):
    some_data.execute("INSERT INTO jobs (source, part, start_date, end_date, status) VALUES ('yahoo', 'ZIM', %s, %s, 'failed')", [TODAY - timedelta(1), TODAY])
    assert "their data may be old: yahoo ZIM." in report.render(some_data, TODAY)


def test_a_failed_load_without_parts_is_named(some_data):
    some_data.execute("INSERT INTO jobs (source, start_date, end_date, status) VALUES ('census', %s, %s, 'failed')", [TODAY - timedelta(1), TODAY])
    assert "their data may be old: census." in report.render(some_data, TODAY)


@pytest.mark.parametrize("samples, weakest", [(80, "0.26"), (5000, "0.03")])  # a quarter is held out
def test_the_answer_says_how_weak_a_lead_could_hide(some_data, monkeypatch, samples, weakest):
    planted(monkeypatch, samples=samples)
    assert f"a correlation weaker than about {weakest} would not" in report.render(some_data, TODAY)


def test_every_source_is_credited():
    assert set(report.CREDIT) == set(connectors.names())
