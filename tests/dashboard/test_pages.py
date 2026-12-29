"""Every page renders: with data, with some sources missing, empty, without tables, without a database."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from psycopg import sql
from streamlit.testing.v1 import AppTest

import pipeline.dashboard
from pipeline import queue, store
from pipeline.config import load_companies
from pipeline.connectors import Observation
from pipeline.analysis import forecast, places
from pipeline.analysis.returns import HORIZONS
from pipeline.dashboard import common, world_map

from made_up import END, fill

EVIL = "<img src=x onerror=alert(1)>"
FOLDER = Path(pipeline.dashboard.__file__).parent
PAGES = ["app", "price_matrix", "shipping", "supply_chain", "explore", "tests", "status"]


def show(page: str) -> AppTest:
    app = AppTest.from_file(str(FOLDER / f"{page}.py"), default_timeout=60).run()
    assert not app.exception, app.exception[0].message
    return app


def text(app: AppTest) -> str:
    return "\n".join(element.value for kind in (app.markdown, app.caption, app.info, app.warning, app.error, app.code, app.subheader) for element in kind)


@pytest.fixture(autouse=True)
def fresh_cache():
    st.cache_data.clear()


def supply(conn) -> None:
    """Cargo, trade, a price and one strike for the supply chain map."""
    days = [END - timedelta(days=n) for n in range(1, 420)]
    store.save(conn, "portwatch_ports", [
        Observation(f"{way}_{ship}_tonnes", port, day, day + timedelta(days=11), tonnes) for day in days for port in ("port1188", "port2027", "port1114")
        for way in ("imports", "exports") for ship, tonnes in (("container", 600.0), ("tanker", 400.0), ("total", 1000.0))])
    store.save(conn, "portwatch", [
        Observation(f"trade_volume_{ship}_tonnes", "Strait of Hormuz", day, day + timedelta(days=9), 500.0) for day in days for ship in ("tanker", "total")])
    store.save(conn, "comtrade", [
        Observation(f"imports_crude_oil_{unit}", pair, date(2024, 12, 31), date(2025, 6, 1), value)
        for pair, value in (("SAU>JPN", 5e7), ("CAN>USA", 9e7), ("KAZ>ITA", 2e7), ("XYZ>JPN", 5.0)) for unit in ("tonnes", "usd")])
    store.save(conn, "yahoo_futures", [Observation("futures_close_usd_per_barrel", "BZ=F", day, day, 80.0) for day in days])
    today = datetime.now(UTC).date()
    conn.cursor().executemany("INSERT INTO conflict_days (day) VALUES (%s)", [(today - timedelta(days=n),) for n in range(1, 30)])
    conn.cursor().executemany(
        "INSERT INTO conflict_events (day, code, lat, lon, country, whole_country, place, first_public, reports, mentions, url) VALUES (%s, '195', %s, %s, 'IR', %s, %s, %s, 50, 90, %s)",
        [(today - timedelta(days=2), 27.2, 56.4, False, EVIL, today, "https://example.com/a"), (today - timedelta(days=2), 32.0, 53.0, True, "Iran", today, None)])


@pytest.fixture
def filled(conn):
    fill(conn)
    conn.execute("TRUNCATE conflict_events, conflict_days")
    supply(conn)
    prices = conn.execute("SELECT entity, observed_date, value FROM series JOIN observations ON id = series_id WHERE metric = 'adj_close_usd'").fetchall()
    store.save(conn, "yahoo", [Observation("close_usd", ticker, day, day, value) for ticker, day, value in prices])
    conn.execute("TRUNCATE disruptions")
    conn.execute(
        "INSERT INTO disruptions (event_id, kind, name, alert, start_date, end_date, places, edited_on)"
        " VALUES (1, 'other', 'Trouble', 'RED', '2025-01-01', NULL, '{Suez Canal,port1170}', '2025-01-02')")
    yield conn
    conn.execute("TRUNCATE disruptions, conflict_events, conflict_days")


@pytest.mark.parametrize("page", PAGES)
def test_with_data(filled, page):
    app = show(page)
    if page == "explore":  # its first choice, Matson, is not in the made-up data
        assert "no dates in common" in text(app)
        app.selectbox(key="y Stock against the market").set_value("TGT").run()
    assert "CSV" in {button.label for button in app.get("download_button")}


@pytest.mark.parametrize("page", PAGES)
def test_an_empty_database_gets_instructions(conn, page):
    assert "uv run pipeline ingest --all" in text(show(page))


@pytest.mark.parametrize("source", ["yahoo", "portwatch", "wikipedia"])
def test_with_one_source_only(filled, source):
    filled.execute("DELETE FROM observations USING series WHERE id = series_id AND source <> %s", [source])
    for page in PAGES:
        show(page)


@pytest.mark.parametrize("page", PAGES)
def test_with_one_day_loaded(filled, page):
    """What an interrupted first load leaves: every series exists, but there is too little to average."""
    filled.execute("DELETE FROM observations o WHERE observed_date > (SELECT min(observed_date) FROM observations WHERE series_id = o.series_id)")
    show(page)


def test_without_tables(conn, monkeypatch):
    name = f"{conn.info.dbname}_bare"
    conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
    conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    monkeypatch.setenv("PGDATABASE", name)
    assert "pipeline migrate" in text(show("price_matrix"))
    conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_without_a_database(monkeypatch):
    monkeypatch.setenv("PGPORT", "1")
    assert "docker compose up" in text(show("status"))


def test_shipping_controls(filled):
    app = show("shipping")
    app.selectbox[0].set_value("Container ships").run()
    app.toggle[0].set_value(True).run()
    assert not app.exception


def test_the_matrix_from_stored_prices(filled):
    app = show("price_matrix")
    names = [company.ticker for company in load_companies()] + list(dict.fromkeys(company.industry for company in load_companies()))
    matrix = app.dataframe[0].value.assign(name=lambda table: table["name"].str.strip()).set_index("name")
    assert sorted(matrix.index) == sorted(names) and len(names) == 17
    assert matrix.loc["TGT", ["5", "20", "60"]].str.contains(r"^\$[\d.]+ to \$[\d.]+ · \d+%$").all()
    assert matrix.loc["Retail", ["5", "20", "60"]].str.contains(r"^[\d.]+ to [\d.]+ · \d+%$").all()  # an index has no dollars
    assert matrix.loc["NKE", "5"] == "No forecast" and "NKE" in text(app) and "No price stored for the newest day." in text(app)
    for name in names:
        app.selectbox(key="name").set_value(name).run()
        assert not app.exception, name


@pytest.fixture
def matrix(filled, monkeypatch) -> dict:
    """The tables behind the price matrix, made up and ready to be changed. $100 ± 10% everywhere, and the model says +5%."""
    dates = pd.bdate_range("2025-01-01", periods=200).astype("datetime64[s]")
    kinds = {company.industry: "industry" for company in load_companies()} | {company.ticker: "stock" for company in load_companies()}
    cells = pd.DataFrame([(name, kind, horizon) for name, kind in kinds.items() for horizon in HORIZONS], columns=forecast.CELL)
    predictions = cells.merge(pd.DataFrame({"date": dates, "outcome_date": dates}), "cross").assign(
        predicted=0.05, low=0.0, high=0.15, low_unchanged=-0.1, high_unchanged=0.1, actual=np.tile([0.12, -0.05], len(cells) * 100))
    tables = {
        "forecasts": cells.assign(as_of=dates[-1], last_date=dates[-1], last=100.0, centre=100.0, low=90.0, high=110.0, uses_model=False, reason=None),
        "scores": forecast.score(predictions).assign(uses_model=False), "predictions": predictions, "notes": ["A note."]}

    def price_matrix(conn):
        return tables

    monkeypatch.setattr(forecast, "price_matrix", price_matrix)
    return tables


def test_the_matrix_says_where_the_model_is_not_used(matrix):
    app = show("price_matrix")
    assert "has not beaten “no change” in **any of the 51 cells** in the backtest before 1 January 2026, so the centre of every range is the last price" in text(app)
    assert "does not prove that there is none" in text(app)
    assert set(app.dataframe[0].value["5"]) == {"$90 to $110 · 20%", "90 to 110 · 20%"}
    assert set(app.dataframe[1].value["centre"]) == {"the last price"}
    assert {"skill", "skill_low", "skill_high", "coverage", "separate_samples", "first_date", "last_date"} <= set(app.dataframe[1].value)
    assert "accurate" not in text(app).lower() and "buy" not in text(app).lower()


def test_the_matrix_shows_the_calculated_price_where_the_model_is_used(matrix):
    cell = (matrix["forecasts"]["name"] == "AMZN") & (matrix["forecasts"]["horizon"] == 20)
    matrix["forecasts"].loc[cell, ["centre", "low", "high", "uses_model"]] = [105.0, 100.0, 115.0, True]
    app = show("price_matrix")
    assert "in **1 of 51 cells**" in text(app)
    assert app.dataframe[0].value.set_index("name").loc["\u2003AMZN"].tolist() == ["$100.00", "$90 to $110 · 20%", "$105, $100 to $115 · 15%", "$90 to $110 · 20%"]
    assert app.dataframe[1].value["centre"].tolist() == ["the last price", "the model's price", "the last price"]


def test_a_late_price_and_a_missing_forecast_are_explained(matrix):
    table = matrix["forecasts"]
    table.loc[table["name"] == "ZIM", "last_date"] = pd.Timestamp("2025-10-03")
    table.loc[(table["name"] == "UPS") & (table["horizon"] == 60), ["centre", "low", "high", "reason"]] = [np.nan, np.nan, np.nan, "Too little history."]
    app = show("price_matrix")
    shown = app.dataframe[0].value.set_index("name")
    assert shown.loc["\u2003ZIM", "last"] == "$100.00 on 3 Oct 2025" and "ZIM (3 Oct 2025)" in app.warning[0].value
    assert shown.loc["\u2003UPS", "60"] == "No forecast" and "No forecast for UPS (60 days). Too little history." in text(app)
    assert app.selectbox(key="name").set_value("UPS").run().dataframe[1].value["centre"].isna().tolist() == [False, False, True]
    table[["centre", "low", "high"]] = np.nan
    st.cache_data.clear()
    app = show("price_matrix")
    assert "There is no forecast yet." in text(app) and "useful part" not in text(app)


def test_the_untouched_period(matrix):
    app = show("price_matrix")
    assert "No result yet" in text(app) and len(app.dataframe) == 2
    assert "chance plays a large part" in text(app) and "not separate pieces of evidence" in text(app) and "scroll down to “Look closer”" in text(app)
    old = matrix["predictions"]
    moved = old.assign(date=old["date"] + pd.DateOffset(years=1), outcome_date=old["outcome_date"] + pd.DateOffset(years=1))
    matrix["predictions"] = pd.concat([old, moved], ignore_index=True)
    st.cache_data.clear()
    # The locked score judges the range that the page shows, although the model would do better in this period.
    app = show("price_matrix")
    locked = app.dataframe[2].value
    assert "No result yet" not in text(app) and len(locked) == 51 and locked["first_date"].min() == pd.Timestamp("2026-01-01")
    assert locked["coverage"].eq(0.5).all()


def test_exploratory_results_say_so(filled):
    app = show("tests")
    assert "Strict: only what was public" in text(app)
    app.segmented_control[0].set_value("exploratory").run()
    assert not app.exception and "Exploratory: pretends" in text(app) and "revised history" in text(app)


def test_explore_any_two_series(filled):
    app = show("explore")
    kinds = app.selectbox(key="x what").options
    app.selectbox(key="y Stock against the market").set_value("TGT").run()
    for kind in kinds:
        app.selectbox(key="x what").set_value(kind).run()
        assert not app.exception, kind
    app.selectbox(key="y what").set_value("Company filing").run()
    assert not app.exception


def test_failed_and_late_jobs_are_shown_with_their_reason_only(filled):
    job = queue.enqueue(filled, "yahoo", END, END, "ZIM")
    filled.execute("UPDATE jobs SET status = 'failed', last_error = %s WHERE id = %s",
                   ['Traceback\n  File "/somewhere/private.py"\nValueError: no prices', job])
    app = show("status")
    table = app.dataframe[1].value
    assert table["last_error"].tolist() == ["ValueError: no prices"]
    assert "▲ Failed jobs" in set(app.dataframe[0].value["state"])


def test_the_portwatch_pause_is_explained(filled, monkeypatch):
    app = show("status")
    assert "pause from early 2027" in text(app)
    assert "◆ Paused by the IMF" not in set(app.dataframe[0].value["state"])  # late, but the pause has not begun

    class Later(date):
        @classmethod
        def today(cls):
            return cls(2027, 3, 1)

    monkeypatch.setattr(common, "date", Later)
    states = show("status").dataframe[0].value.set_index("source")["state"]
    assert states["portwatch"] == states["portwatch_ports"] == "◆ Paused by the IMF" != states["yahoo"]


@pytest.fixture
def drawn(monkeypatch) -> dict:
    """What the supply chain page hands to the browser."""
    seen = {}
    monkeypatch.setattr(world_map, "show", lambda svg, details, colors: seen.update(svg=svg, details=details))
    return seen


def test_the_map_shows_every_followed_place_with_data_once(filled, drawn):
    app = show("supply_chain")
    titles = {detail["title"]: detail for key, detail in drawn["details"].items() if key.startswith("place")}
    assert set(titles) == {"Shanghai, China", "Rotterdam, The Netherlands", "Strait of Hormuz"}
    rows = {name: values for name, *values in titles["Shanghai, China"]["rows"]}
    assert rows["All ships"] == ["2 thousand t"] * 2 and rows["Containers"] == ["1.2 thousand t"] * 2  # both halves, nothing twice
    assert drawn["svg"].count('role="button"') == 3
    assert "Iran war" in " ".join(titles["Strait of Hormuz"]["notes"])
    assert "not observed voyages" in text(app) and "not confirmed events" in text(app)


def test_the_map_draws_the_routes_of_one_commodity(filled, drawn):
    app = show("supply_chain")
    flows = next(table.value for table in app.dataframe if "leaves" in table.value)
    assert flows.set_index("exporter")["note"].to_dict() == {
        "Canada": "Not by sea: mostly pipelines and rail", "Saudi Arabia": "", "Kazakhstan": "Kazakhstan's goods reach the port through Russia",
        "XYZ": "No route: XYZ has no port in config/lanes.toml"}
    assert flows.set_index("exporter")["conflicts"]["Saudi Arabia"] == "Iran war, Strait of Hormuz crisis"
    assert 'class="route conflict"' in drawn["svg"]
    app.selectbox[2].set_value("Kazakhstan to Italy").run()
    assert not app.exception and {detail["title"] for key, detail in drawn["details"].items() if "lane" in key} >= {"Crude oil, 2024: 20 million t a year here"}
    app.selectbox[0].set_value("lithium").run()  # no trade stored
    assert not app.exception and "uv run pipeline ingest comtrade" in text(app) and 'class="route"' not in drawn["svg"]


def test_text_from_the_internet_cannot_become_html(filled, drawn):
    show("supply_chain")
    strikes = [detail for key, detail in drawn["details"].items() if key.startswith("strike")]
    assert [strike["title"] for strike in strikes] == [EVIL]  # as data, and the report about the whole country is no point
    assert "<img" not in drawn["svg"]
    assert world_map._text(f'"{EVIL}') == "&quot;&lt;img src=x onerror=alert(1)&gt;"
    script = (FOLDER / "world_map.js").read_text()
    assert script.count("innerHTML") == 2 and "http" not in script.replace("/^https?:", "") and "@import" not in (FOLDER / "world_map.css").read_text()


def test_the_supply_chain_page_without_the_conflict_tables(filled, drawn):
    filled.execute("ALTER TABLE conflict_events RENAME TO gone")
    try:
        assert "uv run pipeline conflicts" in text(show("supply_chain"))
    finally:
        filled.execute("ALTER TABLE gone RENAME TO conflict_events")


def test_a_pair_that_stopped_trading_is_not_late(filled):
    store.save(filled, "comtrade", [Observation("imports_crude_oil_usd", "IRN>JPN", date(2019, 12, 31), date(2020, 6, 1), 5.0)])
    late = show("status").dataframe[0].value.set_index("source")["late_parts"]["comtrade"]
    assert "IRN" not in late


def test_a_port_without_coordinates_is_named_below_the_map(filled, drawn, monkeypatch):
    known = places.coordinates()
    monkeypatch.setattr(places, "coordinates", lambda: {key: spot for key, spot in known.items() if key != "port1114"})
    assert "Not on the map, because config/ports.toml has no coordinates for them: Rotterdam." in text(show("supply_chain"))
    assert "Rotterdam" not in drawn["svg"] and "Shanghai" in drawn["svg"]
