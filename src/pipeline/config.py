"""What to follow and why: companies, ports, the links between them, and commodities. From config/*.toml.

A mistake in a file, such as a link to a port that is not listed, raises an error.
"""

import re
import tomllib
from dataclasses import dataclass, field
from datetime import date

from pipeline.connectors.portwatch import CHOKEPOINTS
from pipeline.db import ROOT

MOST_PORTS = 45  # the IMF asks for permission before bulk downloads, so stay a small user
PRICE_SOURCES = ("imf_prices", "world_bank_prices", "yahoo_futures")


@dataclass(frozen=True)
class Company:
    ticker: str
    cik: str  # ten digits with leading zeros, as SEC URLs want it
    exposure: list[str]
    wikipedia_articles: list[str]
    reason: str
    industry: str | None = None  # the basket it is part of in the price matrix


@dataclass(frozen=True)
class Port:
    id: str  # PortWatch's, also the entity of source portwatch_ports
    name: str
    country: str
    reason: str


@dataclass(frozen=True)
class Link:
    """What one document says about the places a company depends on."""

    ticker: str
    evidence: str  # "named" or "inferred", see config/exposure.toml
    document: str
    date: date
    url: str
    note: str
    ports: list[str] = field(default_factory=list)
    chokepoints: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DataWarning:
    """A known problem with the data of some places."""

    places: list[str]  # port ids and chokepoint names, or ["all"]
    start: date
    note: str
    document: str
    date: date
    url: str
    end: date | None = None  # None: it goes on


@dataclass(frozen=True)
class Price:
    source: str
    entity: str  # the source's own name for the series
    metric: str  # ends in the unit, such as price_month_usd_per_tonne
    name: str


@dataclass(frozen=True)
class Commodity:
    id: str
    name: str
    group: str
    hs_codes: list[str]
    importers: list[str]  # ISO3
    prices: list[Price]


def load_companies() -> list[Company]:
    return [Company(**company) for company in _read("tickers.toml")["company"]]


def load_ports() -> list[Port]:
    ports = [Port(**port) for port in _read("ports.toml")["port"]]
    if not 0 < len(ports) <= MOST_PORTS:
        raise ValueError(f"ports.toml lists {len(ports)} ports, expected 1 to {MOST_PORTS}")
    if len({port.id for port in ports}) != len(ports):
        raise ValueError("ports.toml lists a port twice")
    for port in ports:
        if not re.fullmatch(r"port\d+", port.id):
            raise ValueError(f"ports.toml: {port.id!r} is not a PortWatch port id")
    return ports


def load_links() -> list[Link]:
    links = [Link(**link) for link in _read("exposure.toml")["link"]]
    tickers = {company.ticker for company in load_companies()}
    country_of = {port.id: port.country for port in load_ports()}
    for link in links:
        where = f"exposure.toml, {link.ticker}, {link.document!r}"
        _known(where, "ticker", [link.ticker], tickers)
        _known(where, "port", link.ports, country_of)
        _known(where, "chokepoint", link.chokepoints, CHOKEPOINTS)
        _known(where, "evidence", [link.evidence], ("named", "inferred"))
        _sourced(where, link)
        if not (link.ports or link.chokepoints or link.countries):
            raise ValueError(f"{where}: names no place")
        if link.evidence == "inferred":  # the document must at least name the port's country
            _known(where, "country of a port", [country_of[port] for port in link.ports], link.countries)
    return links


def load_warnings() -> list[DataWarning]:
    warnings = [DataWarning(**warning) for warning in _read("exposure.toml")["warning"]]
    places = {"all", *CHOKEPOINTS, *(port.id for port in load_ports())}
    for warning in warnings:
        where = f"exposure.toml, warning {warning.note[:40]!r}"
        _known(where, "place", warning.places, places)
        _sourced(where, warning)
        if not warning.places or (warning.end and warning.end < warning.start):
            raise ValueError(f"{where}: no place, or it ends before it starts")
    return warnings


def load_commodities() -> list[Commodity]:
    commodities = [
        Commodity(**{**commodity, "prices": [Price(**price) for price in commodity["prices"]]})
        for commodity in _read("commodities.toml")["commodity"]
    ]
    if len({commodity.id for commodity in commodities}) != len(commodities):
        raise ValueError("commodities.toml lists a commodity twice")
    for commodity in commodities:
        where = f"commodities.toml, {commodity.id}"
        _written(where, "id", [commodity.id, commodity.group], "[a-z_]+")
        _written(where, "HS code", commodity.hs_codes, r"\d{6}")
        _written(where, "importer", commodity.importers, "[A-Z]{3}")
        _written(where, "price metric", [price.metric for price in commodity.prices], r"\w+_usd_per_(tonne|pound|barrel|gallon|mmbtu)")
        _known(where, "price source", [price.source for price in commodity.prices], PRICE_SOURCES)
    return commodities


def price_metrics(source: str) -> dict[str, str]:
    """The metric of every price series that is followed at this source, by the source's name for the series."""
    metrics = {}
    for commodity in load_commodities():
        for price in commodity.prices:  # two commodities may share a series, as ore and metal do
            if price.source == source and metrics.setdefault(price.entity, price.metric) != price.metric:
                raise ValueError(f"commodities.toml gives {price.entity} two metrics")
    return metrics


def _read(name: str) -> dict:
    return tomllib.loads((ROOT / "config" / name).read_text())


def _known(where: str, kind: str, names: list[str], allowed) -> None:
    if unknown := [name for name in names if name not in allowed]:
        raise ValueError(f"{where}: unknown {kind} {', '.join(unknown)}")


def _written(where: str, kind: str, values: list[str], pattern: str) -> None:
    if not values or len(set(values)) != len(values) and kind in ("HS code", "importer"):
        raise ValueError(f"{where}: no {kind}, or one twice")
    if wrong := [value for value in values if not re.fullmatch(pattern, value)]:
        raise ValueError(f"{where}: {', '.join(wrong)} is not a valid {kind}")


def _sourced(where: str, item: Link | DataWarning) -> None:
    if not (item.document and item.note and item.url.startswith("https://") and type(item.date) is date):
        raise ValueError(f"{where}: needs a document, a date, an https url and a note")
