"""What each connector makes of a saved answer, and that it refuses a wrong one."""

import json
import urllib.error
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest

from pipeline import connectors
from pipeline.config import load_commodities, load_companies, load_ports
from pipeline.connectors import (
    Observation,
    _disruptions,
    census,
    comtrade,
    imf_prices,
    keepa,
    portwatch,
    portwatch_ports,
    sec_edgar,
    wikipedia,
    world_bank_prices,
    yahoo,
    yahoo_futures,
)

SUEZ = "portwatch_suez_SYNTHETIC.json"
LOS_ANGELES = "portwatch_ports_los_angeles_SYNTHETIC.json"
DISRUPTIONS = "portwatch_disruptions_SYNTHETIC.json"
WMT_PRICES = "yahoo_WMT_SYNTHETIC.json"
WMT_FILINGS = "sec_edgar_WMT_trimmed.json"
LITHIUM = "comtrade_lithium_SYNTHETIC.json"
POTASH = "comtrade_potash_SYNTHETIC.json"
RELEASES = "comtrade_releases_SYNTHETIC.json"
COBALT = "imf_prices_PCOBA_SYNTHETIC.xml"
PINK_SHEET = "world_bank_prices_2026-12_trimmed.xlsx"
OIL = "yahoo_futures_CL_SYNTHETIC.json"
LATER = datetime(2024, 3, 30, tzinfo=UTC)


def changed(body, edit):
    data = json.loads(body)
    edit(data)
    return json.dumps(data).encode()


def test_all_sources_are_found_and_parts_come_from_config():
    assert connectors.names() == [
        "census", "comtrade", "imf_prices", "keepa", "portwatch", "portwatch_ports", "sec_edgar",
        "wikipedia", "world_bank_prices", "yahoo", "yahoo_futures",
    ]
    tickers = [company.ticker for company in load_companies()]
    assert connectors.parts(sec_edgar) == tickers
    assert connectors.parts(yahoo) == [*tickers, "SPY"]
    assert len(connectors.parts(portwatch)) == 28
    assert connectors.parts(portwatch_ports) == [port.id for port in load_ports()]
    assert connectors.max_parallel("portwatch_ports") == 1
    assert "Nike, Inc." in connectors.parts(wikipedia)
    assert connectors.parts(census) == [None]
    assert connectors.parts(comtrade) == [commodity.id for commodity in load_commodities()]
    assert connectors.max_parallel("comtrade") == 1
    prices = {(price.source, price.entity) for commodity in load_commodities() for price in commodity.prices}
    assert prices == {
        (name, part) for name in ("imf_prices", "world_bank_prices", "yahoo_futures") for part in connectors.parts(connectors.load(name))
    }


# portwatch


def test_portwatch(saved, answer):
    sent = answer(portwatch, saved(SUEZ))
    rows = list(portwatch.fetch(date(2019, 1, 1), date(2019, 1, 3), "Suez Canal"))
    assert len(rows) == 3 * 14
    assert Observation("transits_container", "Suez Canal", date(2019, 1, 1), date(2024, 12, 31), 22) in rows
    assert Observation("trade_volume_total_tonnes", "Suez Canal", date(2019, 1, 3), date(2023, 11, 15), 2954840) in rows
    assert "portid='chokepoint1'" in sent[0]["where"] and "2019-01-03" in sent[0]["where"]


def test_portwatch_dates():
    def available(name, metric, day):
        row = {"date": day, "portname": name, **dict.fromkeys(portwatch.METRICS, 1)}
        day = date.fromisoformat(day)
        return next(o.available_date for o in portwatch.observations([row], day, day, name) if o.metric == metric)

    assert available("Suez Canal", "transits_total", "2026-12-01") == date(2026, 12, 10)
    assert available("Suez Canal", "transits_non_tanker", "2020-01-01") == date(2023, 11, 15)
    assert available("Tsugaru Strait", "transits_total", "2020-01-01") == date(2024, 12, 31)
    assert available("Kerch Strait", "transits_total", "2020-01-01") == date(2025, 12, 31)


def test_portwatch_follows_pages(saved, answer):
    first = changed(saved(SUEZ), lambda d: (d["features"].pop(), d.update(exceededTransferLimit=True)))
    last = changed(saved(SUEZ), lambda d: d.update(features=d["features"][2:]))
    sent = answer(portwatch, first, last)
    assert len(list(portwatch.fetch(date(2019, 1, 1), date(2019, 1, 3), "Suez Canal"))) == 3 * 14
    assert [s["resultOffset"] for s in sent] == [0, 2]


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["features"].pop(1),  # a missing day
        lambda d: d["features"].pop(0),  # a missing start
        lambda d: d["features"].pop(),  # a missing end
        lambda d: d.update(features=[]),
        lambda d: d.update(error={"code": 400}),
        lambda d: d["features"][0]["attributes"].pop("n_total"),
        lambda d: d["features"][0]["attributes"].update(portname="Panama Canal"),
    ],
)
def test_portwatch_refuses_incomplete_answers(saved, answer, edit):
    answer(portwatch, changed(saved(SUEZ), edit))
    with pytest.raises((ValueError, KeyError)):
        list(portwatch.fetch(date(2019, 1, 1), date(2019, 1, 3), "Suez Canal"))


# portwatch_ports


def test_portwatch_ports(saved, answer):
    sent = answer(portwatch, saved(LOS_ANGELES))
    rows = list(portwatch_ports.fetch(date(2026, 12, 1), date(2026, 12, 3), "port664"))
    assert len(rows) == 3 * 21
    first = [r for r in rows if r.observed_date == date(2026, 12, 1)]
    assert Observation("port_calls_container", "port664", date(2026, 12, 1), date(2026, 12, 12), 7) in first
    assert Observation("imports_total_tonnes", "port664", date(2026, 12, 1), date(2026, 12, 12), 1216495) in first
    assert Observation("exports_non_tanker_tonnes", "port664", date(2026, 12, 1), date(2026, 12, 12), 793290) in first
    assert "portid='port664'" in sent[0]["where"] and sent[0]["pause"] >= 10
    assert sent[0]["maxRecordCountFactor"] * 1000 >= sent[0]["resultRecordCount"]


@pytest.mark.parametrize(
    ("port_id", "metric", "public"),
    [
        ("port664", "port_calls_total", date(2023, 11, 15)),
        ("port664", "imports_non_tanker_tonnes", date(2023, 11, 15)),
        ("port664", "imports_general_cargo_tonnes", date(2024, 12, 31)),
        ("port2001", "port_calls_total", date(2024, 12, 31)),
        ("port2288", "port_calls_total", date(2024, 12, 31)),
        ("port2289", "port_calls_total", date(2025, 12, 31)),
        ("port2426", "port_calls_total", date(2025, 12, 31)),
        ("port2430", "port_calls_total", date(2026, 2, 28)),
        ("port2477", "port_calls_total", date(2026, 4, 30)),
        ("port2509", "port_calls_total", date(2026, 11, 30)),
    ],
)
def test_portwatch_ports_history_counts_from_when_the_port_was_added(port_id, metric, public):
    day = date(2020, 1, 1)
    row = {"date": str(day), "portid": port_id, "portname": "X", **dict.fromkeys(portwatch_ports.METRICS, 1)}
    rows = portwatch_ports.observations([row], day, day, port_id, "X")
    assert next(o.available_date for o in rows if o.metric == metric) == public


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["features"].pop(1),  # a missing day
        lambda d: d["features"].pop(),  # a missing end
        lambda d: d["features"].insert(1, d["features"][0]),  # a day twice
        lambda d: d.update(features=[]),
        lambda d: d.update(error={"code": 400}),
        lambda d: d["features"][0]["attributes"].pop("import"),
        lambda d: d["features"][0]["attributes"].update(portname="Long Beach"),
        lambda d: d["features"][0]["attributes"].update(portid="port1"),
    ],
)
def test_portwatch_ports_refuses_wrong_answers(saved, answer, edit, monkeypatch):
    monkeypatch.setattr(portwatch_ports, "LATEST", timedelta(days=-36500))  # as if every day asked for must be there
    answer(portwatch, changed(saved(LOS_ANGELES), edit))
    with pytest.raises((ValueError, KeyError)):
        list(portwatch_ports.fetch(date(2026, 12, 1), date(2026, 12, 3), "port664"))


# disruptions, a table of its own


def test_disruptions(saved, conn, monkeypatch):
    rows, _ = portwatch.parse_page(saved(DISRUPTIONS))
    with pytest.raises(ValueError, match="sent 4 events"):
        _disruptions.parse(rows)
    monkeypatch.setattr(_disruptions, "FEWEST", 4)
    events = _disruptions.parse(rows)
    open_ended = next(e for e in events if e[0] == 1000000)
    assert open_ended[1:] == (
        "other", "Made-up trade disruption", "RED", date(2024, 1, 10), None,
        ["Bab el-Mandeb Strait", "Suez Canal", "Cape of Good Hope"], date(2024, 9, 1),
    )
    _disruptions.save(conn, events)
    seen = conn.execute("SELECT first_seen FROM disruptions WHERE event_id = 1000000").fetchone()
    ended = [(*e[:5], date(2026, 12, 1), *e[6:]) if e[0] == 1000000 else e for e in events]
    _disruptions.save(conn, ended)
    assert conn.execute("SELECT count(*) FROM disruptions").fetchone() == (4,)
    assert conn.execute("SELECT first_seen, end_date FROM disruptions WHERE event_id = 1000000").fetchone() == (*seen, date(2026, 12, 1))


REFUSAL = json.dumps({"error": {"code": 429, "message": "Unable to perform query. Too many requests.", "details": [
    "API calls quota exceeded (9482 request units)! maximum allowed request units (6000) per Minute. Retry after 60 sec."]}}).encode()


@pytest.fixture
def clock(monkeypatch):
    """A clock that only moves when the code sleeps. Returns the list of sleeps."""
    slept = []
    monkeypatch.setattr("time.sleep", slept.append)
    monkeypatch.setattr("time.monotonic", lambda: 1000 + sum(slept))
    monkeypatch.setattr(portwatch, "_refused_since", None)
    return slept


def test_portwatch_waits_as_long_as_the_server_asks(saved, answer, clock):
    sent = answer(portwatch, REFUSAL, REFUSAL, saved(SUEZ))
    assert len(list(portwatch.fetch(date(2019, 1, 1), date(2019, 1, 3), "Suez Canal"))) == 3 * 14
    assert clock == [65, 65] and len(sent) == 3
    assert portwatch._refused_since is None


def test_portwatch_stops_asking_a_server_that_stays_over_its_quota(answer, clock):
    sent = answer(portwatch, *[REFUSAL] * 50)
    for _ in range(5):  # five jobs, but only the first one waits
        with pytest.raises(portwatch.OverQuota, match="not asked again"):
            list(portwatch.fetch(date(2019, 1, 1), date(2019, 1, 3), "Suez Canal"))
    assert len(sent) == len(clock) == portwatch.PATIENCE // 65 + 1


# sec_edgar


def test_sec_names_lengths_and_keeps_every_filing(saved):
    rows = sec_edgar.parse(saved(WMT_FILINGS), "WMT")
    end, filed = date(2019, 7, 31), date(2019, 9, 6)
    assert Observation("revenue_quarter_usd", "WMT", end, filed, 130377000000) in rows
    assert Observation("revenue_6_months_usd", "WMT", end, filed, 254302000000) in rows
    assert Observation("inventory_usd", "WMT", end, filed, 44134000000) in rows
    versions = [r.available_date for r in rows if r.metric == "revenue_quarter_usd" and r.observed_date == end]
    assert versions == [filed, date(2020, 3, 20), date(2020, 9, 2)]


def test_sec_does_not_mix_two_kinds_of_profit(saved):
    # Walmart's 10-Q of 2019-09-06 repeats the earlier quarter only with minority owners' share (3,906 m).
    rows = [r for r in sec_edgar.parse(saved(WMT_FILINGS), "WMT") if r.metric == "net_income_quarter_usd"]
    assert {r.value for r in rows if r.observed_date == date(2019, 4, 30)} == {3842000000}


def test_sec_fills_from_a_lower_tier_until_a_better_one_reports():
    def fact(filed, value):
        return {"start": "2018-01-01", "end": "2018-03-31", "val": value, "form": "10-Q", "filed": filed}

    def tag(*facts):
        return {"units": {"USD": list(facts)}}

    body = json.dumps({"facts": {"us-gaap": {
        "SalesRevenueNet": tag(fact("2018-05-01", 10), fact("2019-08-01", 12)),
        "Revenues": tag(fact("2019-05-01", 11)),
        "NetIncomeLoss": tag(fact("2018-05-01", 1), {**fact("2018-06-01", 2), "form": "DEF 14A"}),
    }}}).encode()
    rows = sec_edgar.parse(body, "X")
    assert [(r.metric, r.value) for r in rows] == [
        ("revenue_quarter_usd", 10), ("revenue_quarter_usd", 11), ("net_income_quarter_usd", 1)
    ]


def test_sec_refuses_a_company_whose_revenue_tag_is_unknown_or_stopped(saved):
    def drop_revenue(data):
        for tag in sum(sec_edgar.CONCEPTS["revenue"], []):
            data["facts"]["us-gaap"].pop(tag, None)

    def stop_revenue(data):
        for tag in sum(sec_edgar.CONCEPTS["revenue"], []):
            for facts in data["facts"]["us-gaap"].get(tag, {"units": {}})["units"].values():
                facts[:] = [f for f in facts if f["end"] == "2019-01-31"]

    for edit in (drop_revenue, stop_revenue):
        with pytest.raises(ValueError, match="revenue"):
            sec_edgar.parse(changed(saved(WMT_FILINGS), edit), "WMT")


def test_sec_asks_by_cik_and_adds_the_contact_only_if_set(saved, answer, monkeypatch):
    monkeypatch.delenv("SEC_CONTACT", raising=False)
    answer(sec_edgar, saved(WMT_FILINGS))
    with pytest.raises(ValueError, match="stop at"):  # the saved answer is years old
        list(sec_edgar.fetch(date(2019, 7, 1), date(2019, 7, 31), "WMT"))
    monkeypatch.setattr(sec_edgar, "STALE_AFTER", timedelta(days=36500))
    sent = answer(sec_edgar, *[saved(WMT_FILINGS)] * 2)
    rows = list(sec_edgar.fetch(date(2019, 7, 1), date(2019, 7, 31), "WMT"))
    assert {r.observed_date for r in rows} == {date(2019, 7, 31)}
    monkeypatch.setenv("SEC_CONTACT", "contact@example.com")
    list(sec_edgar.fetch(date(2019, 7, 1), date(2019, 7, 31), "WMT"))
    assert sent[0]["url"].endswith("CIK0000104169.json")
    assert [s["user_agent"] for s in sent] == ["alt-data-pipeline/0.1", "alt-data-pipeline/0.1 contact@example.com"]


# yahoo


def series(rows, metric):
    return {r.observed_date: r.value for r in rows if r.metric == metric}


def test_yahoo_close_is_the_price_traded_that_day(saved):
    close = series(yahoo.parse(saved(WMT_PRICES), "WMT", LATER), "close_usd")
    assert close[date(2024, 2, 23)] == 153.96  # Yahoo shows 51.32 since the 3-for-1 split
    assert close[date(2024, 2, 26)] == 50.71


def test_yahoo_dividends_are_reinvested_at_the_close(saved):
    def pay_ten_dollars(data):
        for dividend in data["chart"]["result"][0]["events"]["dividends"].values():
            dividend["amount"] = 10

    rows = yahoo.parse(changed(saved(WMT_PRICES), pay_ten_dollars), "WMT", LATER)
    close, adjusted = series(rows, "close_usd"), series(rows, "adj_close_usd")
    before, ex_date = date(2024, 3, 13), date(2024, 3, 14)
    held = (close[ex_date] + 10) / close[before]
    assert adjusted[ex_date] / adjusted[before] == pytest.approx(held, rel=1e-6)


def test_yahoo_small_dividends_give_almost_yahoos_returns(saved):
    body = saved(WMT_PRICES)
    ours = list(series(yahoo.parse(body, "WMT", LATER), "adj_close_usd").values())
    theirs = json.loads(body)["chart"]["result"][0]["indicators"]["adjclose"][0]["adjclose"]
    ratios = [a / b for a, b in zip(ours, theirs, strict=True)]
    assert max(ratios) / min(ratios) - 1 < 1e-4


def test_yahoo_a_new_dividend_or_split_changes_no_earlier_row(saved):
    """The whole point: what Yahoo sends after the split and dividend gives the same old rows."""
    after = yahoo.parse(saved(WMT_PRICES), "WMT", LATER)

    def as_seen_on_23_february(data):
        result = data["chart"]["result"][0]
        result["events"] = {}
        quote = result["indicators"]["quote"][0]
        result["timestamp"] = result["timestamp"][:4]
        for column in ("close", "volume"):
            factor = 3 if column == "close" else 1 / 3
            quote[column] = [value * factor for value in quote[column][:4]]

    before = yahoo.parse(changed(saved(WMT_PRICES), as_seen_on_23_february), "WMT", LATER)
    assert len(before) == 4 * 3
    assert before == after[: len(before)]


def test_yahoo_skips_today(saved):
    during_the_session = datetime(2024, 3, 21, 15, 0, tzinfo=UTC)
    rows = yahoo.parse(saved(WMT_PRICES), "WMT", during_the_session)
    assert max(r.observed_date for r in rows) == date(2024, 3, 20)


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r["meta"].update(dataGranularity="1mo"),
        lambda r: r["meta"].update(currency="EUR"),
        lambda r: r["indicators"]["quote"][0]["close"].pop(),
        lambda r: r["indicators"]["quote"][0].update(close=[None] * len(r["timestamp"])),
        lambda r: r["indicators"]["quote"][0]["close"].__setitem__(slice(5, 12), [None] * 7),  # a hole
    ],
)
def test_yahoo_refuses_wrong_answers(saved, edit):
    with pytest.raises(ValueError):
        yahoo.parse(changed(saved(WMT_PRICES), lambda d: edit(d["chart"]["result"][0])), "WMT", LATER)


def test_yahoo_refuses_prices_that_stopped(saved, answer):
    answer(yahoo, saved(WMT_PRICES))
    with pytest.raises(ValueError, match="stop at 2024-03-21"):
        list(yahoo.fetch(date(2024, 3, 1), date(2024, 3, 21), "WMT"))


# wikipedia


def test_wikipedia(saved, answer):
    sent = answer(wikipedia, saved("wikipedia_nike_2026-12-20_2026-12-26.json"))
    rows = list(wikipedia.fetch(date(2026, 12, 20), date(2026, 12, 26), "Nike, Inc."))
    assert len(rows) == 7
    assert rows[0] == Observation("page_views", "Nike, Inc.", date(2026, 12, 20), date(2026, 12, 22), 1243)
    assert sent[0]["url"].endswith("/user/Nike%2C_Inc./daily/20261220/20261226")


def test_wikipedia_refuses_views_that_stopped(saved, answer):
    answer(wikipedia, changed(saved("wikipedia_nike_2026-12-20_2026-12-26.json"), lambda d: d["items"][0].update(timestamp="2026120100") or d.update(items=d["items"][:1])))
    with pytest.raises(ValueError, match="stop at 2026-12-01"):
        list(wikipedia.fetch(date(2026, 12, 1), date(2026, 12, 26), "Nike, Inc."))


def test_wikipedia_404_is_an_error_unless_the_days_are_too_new(monkeypatch):
    def not_found(url, **options):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(wikipedia, "get", not_found)
    today = datetime.now(UTC).date()
    assert list(wikipedia.fetch(today, today, "Crocs")) == []
    with pytest.raises(urllib.error.HTTPError):
        list(wikipedia.fetch(today - timedelta(days=30), today, "Crocs"))


def test_wikipedia_refuses_other_answers():
    with pytest.raises(ValueError):
        list(wikipedia.parse(b'{"items": []}', "Crocs"))
    with pytest.raises(KeyError):
        list(wikipedia.parse(b'{"rows": []}', "Crocs"))


# census


def test_census(saved, answer):
    answer(census, saved("census_tsadjustedsales_2026-11.xlsx"))
    rows = list(census.fetch(date(2025, 6, 30), date(2026, 3, 31)))
    assert [(r.observed_date, r.available_date) for r in rows] == [
        (date(2025, 6, 30), date(2025, 8, 24)),
        (date(2025, 9, 30), date(2025, 12, 18)),  # delayed by a shutdown
        (date(2025, 12, 31), date(2026, 3, 10)),  # delayed by a shutdown
        (date(2026, 3, 31), date(2026, 5, 25)),
    ]
    assert rows[0].value == 307_325_000_000


def test_census_refuses_old_or_wrong_answers(saved, answer, monkeypatch):
    with pytest.raises(zipfile.BadZipFile):
        census.parse(b"<html>busy</html>")
    monkeypatch.setattr(census, "STALE_AFTER", timedelta(days=0))
    answer(census, saved("census_tsadjustedsales_2026-11.xlsx"))
    with pytest.raises(ValueError, match="stop at 2026-09-30"):
        list(census.fetch(date(2019, 1, 1), date(2026, 12, 27)))
    real = census._cells

    def without_a_quarter(body):
        return {n: row for n, row in real(body).items() if not row.get("B", "").startswith("2nd quarter 2025")}

    monkeypatch.setattr(census, "_cells", without_a_quarter)
    with pytest.raises(ValueError, match="missing"):
        census.parse(saved("census_tsadjustedsales_2026-11.xlsx"))


# comtrade


@pytest.fixture(autouse=True)
def forget_releases():
    comtrade._releases.cache_clear()


def test_comtrade(saved, answer):
    sent = answer(comtrade, saved(RELEASES), saved(LITHIUM))
    rows = list(comtrade.fetch(date(2024, 1, 1), date(2025, 12, 30), "lithium"))  # 2025 is not over in this range
    end = date(2024, 12, 31)
    # Hydroxide and carbonate added together, and public the day after Korea's figures of 15 April 2025.
    assert Observation("imports_lithium_tonnes", "CHN>KOR", end, date(2025, 4, 16), pytest.approx(4578)) in rows
    assert {r.available_date for r in rows if r.entity.endswith(">JPN")} == {date(2025, 2, 16)}
    assert {r.metric for r in rows} == {"imports_lithium_tonnes", "imports_lithium_usd"}
    assert "TWN>JPN" in {r.entity for r in rows}  # which the UN calls S19
    assert not any("W00" in r.entity for r in rows)
    assert len({(r.metric, r.entity) for r in rows}) == len(rows)
    assert len(sent) == 2 and sent[1]["pause"] >= 4
    assert (sent[1]["period"], sent[1]["cmdCode"], sent[1]["reporterCode"]) == (2024, "282520,283691", "156,410,392,842,528")


def test_comtrade_weights(saved):
    def tonnes(body):
        rows = comtrade.observations(json.loads(body)["data"], "potash", 2024, {"BRA": date(2025, 6, 1)})
        return {r.entity: r.value for r in rows if r.metric == "imports_potash_tonnes"}

    def second_quantity_in_another_unit(data):
        for row in data["data"]:
            row.update(altQtyUnitCode=32)

    everything = tonnes(saved(POTASH))
    assert everything["SWE>BRA"] == 5.776  # the net weight is empty, the second quantity is 5776 kg
    assert sum(everything.values()) == pytest.approx(60_675, abs=10)  # what Brazil gives for the world
    without = tonnes(changed(saved(POTASH), second_quantity_in_another_unit))
    assert everything.keys() - without.keys() == {"SWE>BRA"}


def test_comtrade_a_flow_with_one_weight_missing_has_no_tonnes(saved):
    def forget_carbonate(data):
        for row in data["data"]:
            if row["cmdCode"] == "283691":
                row.update(netWgt=None, altQty=0)

    rows = json.loads(changed(saved(LITHIUM), forget_carbonate))["data"]
    found = list(comtrade.observations(rows, "lithium", 2024, {"JPN": date(2025, 6, 1), "KOR": date(2025, 6, 1)}))
    assert "imports_lithium_usd" in {r.metric for r in found if r.entity == "CHN>KOR"}
    assert "imports_lithium_tonnes" not in {r.metric for r in found if r.entity == "CHN>KOR"}


def test_comtrade_asks_again_in_halves_when_the_answer_was_cut_off(saved, answer, monkeypatch):
    monkeypatch.setattr(comtrade, "MOST_ROWS", 46)  # as many as the saved answer has
    of = {iso: changed(saved(LITHIUM), lambda d: d.update(
        data=[r for r in d["data"] if r["reporterISO"] == iso], count=sum(r["reporterISO"] == iso for r in d["data"])
    )) for iso in ("JPN", "KOR")}
    sent = answer(comtrade, saved(LITHIUM), of["JPN"], of["KOR"])
    assert len(comtrade._download(2024, ["282520", "283691"], [392, 410])) == 46
    assert [s["reporterCode"] for s in sent] == ["392,410", "392", "410"]
    answer(comtrade, saved(LITHIUM))
    with pytest.raises(ValueError, match="cut off"):
        comtrade._download(2024, ["282520", "283691"], [392])


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.update(data=[r for r in d["data"] if r["partnerISO"] != "CHL"], count=sum(r["partnerISO"] != "CHL" for r in d["data"])),  # partners no longer add up to the world
        lambda d: d.update(data=[r for r in d["data"] if r["partnerISO"] != "W00"], count=42),
        lambda d: d.update(count=99),
        lambda d: d.update(error="busy"),
        lambda d: d["data"][0].update(refYear=2023),
        lambda d: d["data"][0].update(flowCode="X"),
    ],
)
def test_comtrade_refuses_wrong_answers(saved, answer, edit):
    answer(comtrade, saved(RELEASES), changed(saved(LITHIUM), edit))
    with pytest.raises(ValueError):
        list(comtrade.fetch(date(2024, 1, 1), date(2024, 12, 31), "lithium"))


def test_comtrade_refuses_an_unknown_importer_and_a_year_nobody_reported(saved, answer):
    answer(comtrade, saved(RELEASES))
    with pytest.raises(ValueError, match="no reports from .*ESP"):
        list(comtrade.fetch(date(2024, 1, 1), date(2024, 12, 31), "crude_oil"))
    with pytest.raises(ValueError, match="no importer has reported 2022"):  # the saved list starts in 2023
        list(comtrade.fetch(date(2022, 1, 1), date(2022, 12, 31), "lithium"))


# imf_prices


def test_imf_prices(saved, answer):
    sent = answer(imf_prices, saved(COBALT))
    rows = list(imf_prices.fetch(date(2026, 10, 1), date(2026, 11, 30), "PCOBA"))
    assert rows == [
        Observation("price_month_usd_per_tonne", "PCOBA", date(2026, 10, 31), date(2026, 12, 30), 39000.125),
        Observation("price_month_usd_per_tonne", "PCOBA", date(2026, 11, 30), date(2027, 1, 29), 38000.0625),
    ]
    assert "G001.PCOBA.USD.M" in sent[0]["url"]


def test_imf_prices_refuses_wrong_or_old_answers(saved, answer, monkeypatch):
    with pytest.raises(ValueError, match="unexpected"):
        imf_prices.parse(saved(COBALT), "PCOPP")
    with pytest.raises(ValueError, match="unexpected"):
        imf_prices.parse(saved(COBALT).replace(b'SCALE="0"', b'SCALE="3"'), "PCOBA")
    monkeypatch.setattr(imf_prices, "STALE_AFTER", timedelta(days=0))
    answer(imf_prices, saved(COBALT))
    with pytest.raises(ValueError, match="stop at 2026-11-30"):
        list(imf_prices.fetch(date(2026, 1, 1), date(2026, 12, 29), "PCOBA"))


# world_bank_prices


PAGE = b'<a href="https://thedocs.worldbank.org/en/doc/74e8-0050012026/related/CMO-Historical-Data-Monthly.xlsx">Monthly prices</a>'


def test_world_bank_prices(saved, answer, monkeypatch):
    sent = answer(world_bank_prices, PAGE, saved(PINK_SHEET))
    rows = list(world_bank_prices.fetch(date(2026, 11, 1), date(2026, 11, 30), "Potassium chloride"))
    assert rows == [Observation("price_month_usd_per_tonne", "Potassium chloride", date(2026, 11, 30), date(2026, 12, 15), 354.3)]
    assert sent[1]["url"].endswith("0050012026/related/CMO-Historical-Data-Monthly.xlsx")
    assert world_bank_prices.parse(saved(PINK_SHEET), "Urea")[-1].value == 414.4
    # DAP has no price in January 1960, only dots.
    monkeypatch.setattr(world_bank_prices, "price_metrics", lambda source: {"DAP": "price_month_usd_per_tonne"})
    assert min(r.observed_date for r in world_bank_prices.parse(saved(PINK_SHEET), "DAP")) > date(2026, 1, 1)


def test_world_bank_prices_refuses_other_units_columns_and_pages(saved, answer, monkeypatch):
    answer(world_bank_prices, b"<html>moved</html>")
    with pytest.raises(ValueError, match="no link"):
        list(world_bank_prices.fetch(date(2026, 1, 1), date(2026, 12, 1), "Urea"))
    monkeypatch.setattr(world_bank_prices, "price_metrics", lambda source: {"Urea": "price_month_usd_per_barrel", "Ure": "price_month_usd_per_tonne"})
    for name in ("Urea", "Ure"):
        with pytest.raises(ValueError, match="expected one column"):
            world_bank_prices.parse(saved(PINK_SHEET), name)
    monkeypatch.undo()
    monkeypatch.setattr(world_bank_prices, "STALE_AFTER", timedelta(days=0))
    answer(world_bank_prices, PAGE, saved(PINK_SHEET))
    with pytest.raises(ValueError, match="stop at 2026-11-30"):
        list(world_bank_prices.fetch(date(2026, 1, 1), date(2026, 12, 1), "Urea"))


# yahoo_futures


def test_yahoo_futures(saved):
    rows = yahoo_futures.parse(saved(OIL), "CL=F", LATER)
    assert Observation("futures_close_usd_per_barrel", "CL=F", date(2020, 4, 20), date(2020, 4, 21), -12.5) in rows
    during_the_day = datetime(2020, 4, 24, 15, tzinfo=UTC)
    assert yahoo_futures.parse(saved(OIL), "CL=F", during_the_day)[-1].observed_date == date(2020, 4, 23)


def test_yahoo_futures_refuses_wrong_or_old_answers(saved, answer):
    with pytest.raises(ValueError, match="not daily"):
        yahoo_futures.parse(saved(OIL), "BZ=F", LATER)

    def lose_a_week(data):
        data["chart"]["result"][0]["indicators"]["quote"][0]["close"][1:7] = [None] * 6

    with pytest.raises(ValueError, match="jump from 2020-04-13 to 2020-04-22"):
        yahoo_futures.parse(changed(saved(OIL), lose_a_week), "CL=F", LATER)
    answer(yahoo_futures, saved(OIL))
    with pytest.raises(ValueError, match="stop at 2020-04-24"):
        list(yahoo_futures.fetch(date(2020, 4, 1), date(2020, 4, 30), "CL=F"))


# keepa: the fixture is synthetic, and nothing here has met the real service


def test_keepa(saved, answer, monkeypatch):
    monkeypatch.setenv("KEEPA_API_KEY", "not-a-key")
    rows = keepa.parse(saved("keepa_SYNTHETIC.json"), "B000000000", today=date(2027, 1, 5))
    assert rows == [
        # Two ranks on 1 January: the last counts. No rank (-1) on the 3rd. The 5th is not over.
        Observation("amazon_sales_rank", "B000000000", date(2027, 1, 1), date(2027, 1, 2), 1400),
        Observation("amazon_sales_rank", "B000000000", date(2027, 1, 2), date(2027, 1, 3), 1200),
        Observation("amazon_sales_rank", "B000000000", date(2027, 1, 4), date(2027, 1, 5), 900),
    ]
    sent = answer(keepa, saved("keepa_SYNTHETIC.json"))
    list(keepa.fetch(datetime.now(UTC).date() - timedelta(days=9), date(2027, 1, 5), "B000000000"))
    assert sent[0]["days"] == 10


def test_keepa_refuses_errors_and_products_without_history():
    for body in (b'{"error": {"message": "no tokens"}}', b'{"products": []}', b'{"products": [{"asin": "X", "csv": null}]}'):
        with pytest.raises(ValueError):
            keepa.parse(body, "X", date(2027, 1, 5))


def test_keepa_needs_a_key_and_a_product(monkeypatch, tmp_path):
    monkeypatch.delenv("KEEPA_API_KEY", raising=False)
    assert connectors.missing_env(keepa) == ["KEEPA_API_KEY"]
    empty = tmp_path / "amazon_products.toml"
    empty.write_text("")
    monkeypatch.setattr(keepa, "PRODUCTS_FILE", empty)
    with pytest.raises(ValueError, match="lists no products"):
        keepa.parts()
    empty.write_text('[[product]]\nasin = "B000000000"\nticker = "CROX"\nname = "Example"\n')
    assert keepa.parts() == ["B000000000"]
