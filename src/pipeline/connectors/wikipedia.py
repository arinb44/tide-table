"""Daily views of English Wikipedia articles, a stand-in for interest in a brand.

Entity: the article title exactly as in config/tickers.toml, so a company's
wikipedia_articles leads from a ticker to its rows. Metric: page_views, by people only
(known bots are excluded), on all devices, per UTC day.

available_date: the day plus 2. Wikimedia loads a day after it ends in UTC. That usually takes
a few hours, but its documentation warns of 24 hours or more.

Views belong to a title, not a subject. If an article is renamed, its count drops to almost
nothing under the old title: add the new title to the config. A day the answer leaves out had
no views or failed to load; the two look the same, so it stays missing rather than becoming 0.
"""

import json
import urllib.error
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote

from pipeline.config import load_companies
from pipeline.connectors import Observation
from pipeline.connectors._http import get

URL = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user"
LAG = timedelta(days=2)
# Wikimedia allows 10 requests a minute to a client that gives no contact address.
MAX_PARALLEL = 1
PAUSE = 7


def parts() -> list[str]:
    return [article for company in load_companies() for article in company.wikipedia_articles]


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    title = quote(part.replace(" ", "_"), safe="")
    try:
        body = get(f"{URL}/{title}/daily/{start:%Y%m%d}/{end:%Y%m%d}", pause=PAUSE)
    except urllib.error.HTTPError as error:
        # 404 means "no views in this range": normal for days not loaded yet, otherwise a wrong title.
        if error.code == 404 and start > datetime.now(UTC).date() - timedelta(days=4):
            return
        raise
    observations = list(parse(body, part))
    newest = max(o.observed_date for o in observations)
    if newest < min(end, datetime.now(UTC).date()) - timedelta(days=10):
        raise ValueError(f"{part}: views stop at {newest}, asked for up to {end}")
    yield from observations


def parse(body: bytes, article: str) -> Iterator[Observation]:
    items = json.loads(body)["items"]
    if not items:
        raise ValueError(f"{article}: empty answer")
    for item in items:
        if item["article"] != article.replace(" ", "_") or item["granularity"] != "daily":
            raise ValueError(f"{article}: unexpected row {item!r:.300}")
        day = datetime.strptime(item["timestamp"], "%Y%m%d00").date()
        yield Observation("page_views", article, day, day + LAG, item["views"])
