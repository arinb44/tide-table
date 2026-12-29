"""Amazon sales rank per product, from Keepa (keepa.com, paid).

Off until KEEPA_API_KEY is set and config/amazon_products.toml lists a product. Written
from Keepa's published API client and tested on a made-up answer only: it has never been
run against the real service. Check the first load by hand.

Entity: the ASIN, Amazon's product number; the config maps it to a ticker. Metric:
amazon_sales_rank, where 1 is the best seller, so a falling number means rising sales. It is
the rank in the product's main category, and is not comparable between categories.

Keepa records a rank when it changes. We keep the last one of each UTC day, and nothing for
a day without a record or that ends without a rank (-1).

available_date: the next day. Keepa shows a rank within minutes of seeing it, but a day's last
rank is only known when the day is over. The current day is skipped.
"""

import json
import os
import tomllib
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

from pipeline.connectors import Observation
from pipeline.connectors._http import get
from pipeline.db import ROOT

REQUIRED_ENV = ("KEEPA_API_KEY",)
MAX_PARALLEL = 1  # requests are paid for with tokens that refill slowly

PRODUCTS_FILE = ROOT / "config" / "amazon_products.toml"
US_STORE = 1
SALES_RANK = 3  # position of the sales rank in Keepa's "csv" list of histories
EPOCH = datetime(2011, 1, 1, tzinfo=UTC)


def parts() -> list[str]:
    asins = [product["asin"] for product in tomllib.loads(PRODUCTS_FILE.read_text()).get("product", [])]
    if not asins:
        raise ValueError(f"KEEPA_API_KEY is set, but config/{PRODUCTS_FILE.name} lists no products")
    return asins


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    today = datetime.now(UTC).date()
    params = {
        "key": os.environ["KEEPA_API_KEY"],
        "domain": US_STORE,
        "asin": part,
        "days": max(1, (today - start).days + 1),  # only this much history
    }
    body = get("https://api.keepa.com/product", params, pause=1)
    yield from (o for o in parse(body, part, today) if start <= o.observed_date <= end)


def parse(body: bytes, asin: str, today: date) -> list[Observation]:
    data = json.loads(body)
    if data.get("error"):
        raise ValueError(f"Keepa error: {data['error']!r:.300}")
    product = next((p for p in data.get("products") or [] if p["asin"] == asin), None)
    history = product and product.get("csv") and product["csv"][SALES_RANK]
    if not history:
        raise ValueError(f"{asin}: Keepa sent no sales rank history")
    last_of_day = {}  # the history is one flat list: minute, rank, minute, rank, ...
    for minute, rank in zip(history[::2], history[1::2], strict=True):
        last_of_day[(EPOCH + timedelta(minutes=minute)).date()] = rank
    return [
        Observation("amazon_sales_rank", asin, day, day + timedelta(days=1), rank)
        for day, rank in last_of_day.items()
        if rank != -1 and day < today
    ]
