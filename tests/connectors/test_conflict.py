"""Conflict: the GDELT loader, the levels made from its reports, and the named conflicts.

gdelt_trimmed.zip holds 25 real daily files, cut down to the military codes near six places and
the columns that are read, plus every tenth row that the loader must drop. The days are samples:
12 to 13 from each 35-day period before the two attacks, with 4 of the last 7 days.
"""

import io
import urllib.error
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest

from pipeline.analysis import conflict, places
from pipeline.config import load_ports
from pipeline.connectors import _gdelt

CUBA, IRAN = date(2026, 12, 28), date(2026, 3, 1)
DAY = timedelta(days=1)


def packed(text):
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as archive:
        archive.writestr("x.export.CSV", text)
    return body.getvalue()


def row(day="20261228", code="195", one="USA", other="CUB", military="", country="CU", lat="23.1", lon="-82.4",
        mentions="2", source="https://example.com/a", region="", precision="4", place="Havana, La Habana, Cuba"):
    cells = [""] * _gdelt.COLUMNS
    for column, value in {1: day, 7: one, 12: military, 17: other, 26: code, 31: mentions, 49: precision, 50: place, 51: country, 52: region,
                          53: lat, 54: lon, 57: source}.items():
        cells[column] = value
    return "\t".join(cells)


@pytest.fixture(autouse=True)
def small_files(monkeypatch):
    monkeypatch.setattr(_gdelt, "FEWEST", 1)


@pytest.fixture
def empty(conn):
    conn.execute("TRUNCATE conflict_events, conflict_days")
    return conn


@pytest.fixture
def files(saved):
    archive = zipfile.ZipFile(io.BytesIO(saved("gdelt_trimmed.zip")))
    return {datetime.strptime(name[:8], "%Y%m%d").date(): packed(archive.read(name)) for name in archive.namelist()}


@pytest.fixture
def loaded(empty, files):
    for day, body in files.items():
        _gdelt.save(empty, day, _gdelt.parse(body, day))
    return empty


def level(conn, as_of):
    return conflict.levels(conn, as_of).set_index("place")


# the loader


def test_keeps_military_force_and_joins_reports_of_one_event():
    kept = _gdelt.parse(packed("\n".join([
        row(), row(mentions="5", source="https://example.com/b"), row(one="", military="MIL", mentions="1"),
        row(code="194", source="BBC Monitoring"),
        row(code="180"),  # not military force
        row(one="CUB"), row(one=""),  # one country and no soldiers: usually crime
        row(lat=""),
        row(day="20251228"), row(day="20261220"),  # an anniversary, and 8 days ago
    ]) + "\n"), CUBA)
    assert kept == [
        (CUBA, "195", 23.1, -82.4, "CU", False, "Havana, La Habana, Cuba", CUBA + DAY, 2, 8, "https://example.com/b"),
        (CUBA, "194", 23.1, -82.4, "CU", False, "Havana, La Habana, Cuba", CUBA + DAY, 1, 2, None),
    ]


def test_strikes_abroad_do_not_count_where_they_are_announced():
    def kept(**cells):
        return bool(_gdelt.parse(packed(row(country="US", **cells)), CUBA))

    assert not kept(one="USA", other="IRN", military="MIL")
    assert not kept(one="IRN", other="USA", region="USDC")
    assert kept(one="IRN", other="USA", region="USNY")


def test_refuses_broken_files(monkeypatch):
    with pytest.raises(ValueError, match="57 columns"):
        _gdelt.parse(packed(row().rsplit("\t", 1)[0]), CUBA)
    with pytest.raises(zipfile.BadZipFile):
        _gdelt.parse(b"<html>busy</html>", CUBA)
    monkeypatch.setattr(_gdelt, "FEWEST", 2)
    with pytest.raises(ValueError, match="1 rows"):
        _gdelt.parse(packed(row()), CUBA)


def test_an_event_keeps_its_first_public_day_in_any_order(empty):
    first, later = CUBA, CUBA + 2 * DAY
    for order in ([first, later], [later, first], [first, first]):
        empty.execute("TRUNCATE conflict_events, conflict_days")
        for day in order:
            _gdelt.save(empty, day, _gdelt.parse(packed(row(mentions="9" if day == later else "2")), day))
        assert empty.execute("SELECT day, first_public, mentions FROM conflict_events").fetchall() == [(CUBA, CUBA + DAY, 2)]


def test_a_stopped_load_goes_on_where_it_was(empty, monkeypatch):
    today = datetime.now(UTC).date()
    days = [today - n * DAY for n in range(5, 0, -1)]
    monkeypatch.setattr(_gdelt, "FIRST_DAY", days[0])
    trouble, asked = {}, []

    def get(url, **options):
        day = datetime.strptime(url.rsplit("/", 1)[1][:8], "%Y%m%d").date()
        asked.append(day)
        assert options["pause"] >= 1
        if isinstance(trouble.get(day), Exception):
            raise trouble[day]
        return trouble.get(day) or packed(row(day=f"{day:%Y%m%d}"))

    monkeypatch.setattr(_gdelt, "get", get)
    trouble[days[2]] = TimeoutError("the network is down")
    with pytest.raises(TimeoutError):
        _gdelt.main()
    assert asked == days[:3]

    asked.clear()
    trouble[days[2]] = b"not a zip"  # the days after a broken file are still loaded
    trouble[days[4]] = urllib.error.HTTPError("", 404, "Not Found", None, None)  # not published yet
    with pytest.raises(SystemExit, match="1 days"):
        _gdelt.main()
    assert asked == days[2:]

    asked.clear()
    trouble.clear()
    _gdelt.main()
    assert asked == [days[2], days[4]]
    _gdelt.main()
    assert asked == [days[2], days[4]]
    assert empty.execute("SELECT count(*), count(DISTINCT day) FROM conflict_events").fetchone() == (5, 5)


# levels


def test_the_attacks_on_cuba_and_iran_stand_out_and_quiet_places_do_not(loaded):
    cuba, iran = level(loaded, CUBA + DAY), level(loaded, IRAN + DAY)
    assert list(cuba.index) == list(places.place_names())
    assert cuba.loc["Yucatan Channel", "level"] == cuba.loc["Windward Passage", "level"] == "high"
    assert iran.loc["Strait of Hormuz", "level"] == "high"
    assert cuba.loc["Yucatan Channel", "reports_7d"] > 10 * cuba.loc["Yucatan Channel", "usual_7d"]
    assert iran.loc["Strait of Hormuz", "reports_7d"] > 10 * iran.loc["Strait of Hormuz", "usual_7d"]
    for quiet in ("port572", "port1201", "port826"):  # Kingston, Singapore, and Norfolk near Washington
        assert cuba.loc[quiet, "level"] == iran.loc[quiet, "level"] == "normal"
    assert set(cuba["newest"]) == {CUBA}


def test_nothing_is_used_before_it_was_public(loaded):
    before = level(loaded, CUBA)  # the strike was that night; its file came out the next day
    assert before.loc["Yucatan Channel", "level"] == "unknown"  # only 3 of the 7 days are in the sample
    assert before.loc["Yucatan Channel", "newest"] == CUBA - DAY
    assert conflict.events(loaded, CUBA)["first_public"].max() == CUBA
    assert loaded.execute("SELECT min(first_public - day), max(first_public - day) FROM conflict_events").fetchone() == (1, 8)
    known = conflict.levels(loaded, IRAN + DAY)
    loaded.execute("DELETE FROM conflict_events WHERE first_public > %s", [IRAN + DAY])
    loaded.execute("DELETE FROM conflict_days WHERE day > %s", [IRAN])
    assert known.equals(conflict.levels(loaded, IRAN + DAY))


def test_too_little_data_is_unknown(empty):
    nothing = conflict.levels(empty, CUBA)
    assert set(nothing["level"]) == {"unknown"} and nothing["newest"].isna().all()
    for n in range(conflict.WINDOW + conflict.FEWEST_USUAL - 1):
        _gdelt.save(empty, CUBA - n * DAY, [])
    assert set(conflict.levels(empty, CUBA + DAY)["level"]) == {"unknown"}
    _gdelt.save(empty, CUBA - 20 * DAY, [])
    assert set(conflict.levels(empty, CUBA + DAY)["level"]) == {"normal"}


def test_distance_and_countries():
    assert conflict._km(51.92, 4.22, 51.5, -0.13) == pytest.approx(304, abs=5)
    assert conflict._km(0, 179.5, 0, -179.5) == pytest.approx(111, abs=1)
    missing = {port.country for port in load_ports()} - set(conflict.FIPS) - conflict.WIDE
    assert not missing, "add these countries to FIPS or WIDE in analysis/conflict.py"
    assert set(conflict.SHORES) <= set(places.place_names())


def test_a_report_that_names_only_a_country_is_not_a_point_on_the_map(empty):
    # The middle of Israel is near the Suez Canal, but such a report says nothing about the canal.
    body = packed("\n".join(row(country="IS", lat="31.5", lon="34.75", source=f"https://example.com/{n}", precision="1", place="Israel")
                            for n in range(40)))
    for n in range(conflict.WINDOW + conflict.FEWEST_USUAL):
        _gdelt.save(empty, CUBA - n * DAY, _gdelt.parse(body, CUBA) if n == 0 else [])
    now = level(empty, CUBA + DAY)
    assert now.loc["Suez Canal", "reports_7d"] == 0 and now.loc["port435", "level"] == "high"  # Haifa is in Israel
    assert conflict.events(empty, CUBA + DAY)[["whole_country", "place"]].values.tolist() == [[True, "Israel"]]


# named conflicts


def test_named_conflicts():
    now = {c.name: c for c in conflict.named(date(2026, 12, 29))}
    assert set(now) == {"Iran war", "Strait of Hormuz crisis", "US strikes on Cuba", "Red Sea attacks", "Black Sea war"}
    assert now["US strikes on Cuba"].countries == ["CUB"]
    assert {c.name for c in conflict.named(date(2026, 2, 27))} == {"Red Sea attacks", "Black Sea war"}


@pytest.mark.parametrize("change", [
    ('["Strait of Hormuz", "port435"]', '["port1"]'),
    ('"IRN", "ISR"', '"IR", "ISR"'),
    ("https://en.wikipedia.org/wiki/2026_Iran_war", "http://en.wikipedia.org/wiki/2026_Iran_war"),
    ("start = 2026-02-28", "start = 2026-02-28\nend = 2026-02-27"),
])
def test_a_mistake_in_the_file_is_an_error(change, tmp_path, monkeypatch):
    text = (conflict.ROOT / "config" / "conflicts.toml").read_text()
    assert change[0] in text
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "conflicts.toml").write_text(text.replace(*change, 1))
    monkeypatch.setattr(conflict, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="Iran war"):
        conflict.load_conflicts()
