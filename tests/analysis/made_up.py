"""A small made-up database for tests: a few companies, ports and years."""

from datetime import date, timedelta

import numpy as np

from pipeline import store
from pipeline.config import load_companies, load_links
from pipeline.connectors import Observation, portwatch, portwatch_ports

START, END = date(2022, 6, 1), date(2025, 12, 1)
TICKERS = ("TGT", "ZIM", "SPY")


def fill(conn) -> None:
    rng = np.random.default_rng(5)
    days = [START + timedelta(days=i) for i in range((END - START).days)]
    links = [link for link in load_links() if link.ticker in TICKERS]
    ports = sorted({port for link in links for port in link.ports} | {"port2066", "port826"})
    straits = sorted({strait for link in links for strait in link.chokepoints})
    titles = [title for company in load_companies() if company.ticker in TICKERS for title in company.wikipedia_articles]

    for source, module, prefix, entities in (
        ("portwatch_ports", portwatch_ports, "port_calls", ports), ("portwatch", portwatch, "transits", straits),
    ):
        store.save(conn, source, [
            Observation(metric, entity, day, max(day + module.LAG, module._public_since(entity, metric)), float(rng.poisson(20)))
            for metric in (f"{prefix}_container", f"{prefix}_total") for entity in entities for day in days
        ])
    store.save(conn, "wikipedia", [
        Observation("page_views", title, day, day + timedelta(days=2), float(rng.poisson(900))) for title in titles for day in days
    ])
    trading = [day for day in days if day.weekday() < 5]
    for ticker in TICKERS:
        prices = 100 * np.cumprod(1 + rng.normal(0, 0.01, len(trading)))
        store.save(conn, "yahoo", [Observation("adj_close_usd", ticker, day, day, float(price)) for day, price in zip(trading, prices)])
    ends = [date(year, month, 30) for year in range(2022, 2026) for month in (6, 9) if date(year, month, 30) < END]
    store.save(conn, "census", [
        Observation("ecommerce_sales_quarter_sa_usd", "US", day, day + timedelta(days=55), 3e11 + i * 1e9) for i, day in enumerate(ends)
    ])
    store.save(conn, "sec_edgar", [
        Observation("revenue_quarter_usd", "TGT", day, day + timedelta(days=30), 2.5e10 + i * 1e8) for i, day in enumerate(ends)
    ])
