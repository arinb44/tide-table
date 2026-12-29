'''Connectors: one module per data source, found automatically.

To add a source, create `src/pipeline/connectors/<source>.py`. The file name is the
source name, so `yahoo.py` is run by `pipeline ingest yahoo` and stored as source
"yahoo". Nothing else needs editing. Files starting with `_` are ignored, so shared
helpers can live in `_helpers.py`.

A complete connector:

    """Widget sales from example.com. Published two days after the day they describe."""

    import json
    import urllib.request
    from collections.abc import Iterator
    from datetime import date, timedelta

    from pipeline.connectors import Observation

    REQUIRED_ENV = ("WIDGET_API_KEY",)   # optional, leave out if no key is needed

    def fetch(start: date, end: date) -> Iterator[Observation]:
        url = f"https://example.com/sales?from={start}&to={end}"
        with urllib.request.urlopen(url, timeout=30) as response:
            for row in json.load(response):
                day = date.fromisoformat(row["day"])
                yield Observation(
                    metric="units_sold",
                    entity="AMZN",
                    observed_date=day,
                    available_date=day + timedelta(days=2),
                    value=row["units"],
                )

What the module must have
    fetch(start, end)   Yields an Observation for every value whose observed_date is
                        from start to end, both included. With parts() below, it is
                        fetch(start, end, part) and yields that part only.
What it may have
    parts()             Splits the work, see "Splitting a source into parts".
    MAX_PARALLEL        How many jobs of this source may run at once, counted over all
                        workers. Default 2, at least 1.
    REQUIRED_ENV        Names of environment variables it cannot work without. If one is
                        unset, `ingest --all` skips the source and says why. Their values
                        are blanked out of stored error messages.

Splitting a source into parts
    Do this when the source is asked once per ticker, article, chokepoint or series.
    `pipeline ingest` then makes one job per part: a bad ticker fails and is retried
    alone, and several workers share the source. A complete connector with parts:

    """Daily visitors per company from example.com. Published the next day."""

    import json
    import time
    import urllib.request
    from collections.abc import Iterator
    from datetime import date, timedelta

    from pipeline.config import load_companies
    from pipeline.connectors import Observation

    MAX_PARALLEL = 1   # optional: this site allows one connection at a time

    def parts() -> list[str]:
        return [company.ticker for company in load_companies()]

    def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
        time.sleep(0.5)   # the site allows 2 requests per second
        url = f"https://example.com/visitors/{part}?from={start}&to={end}"
        with urllib.request.urlopen(url, timeout=30) as response:
            for row in json.load(response):
                day = date.fromisoformat(row["day"])
                yield Observation("visitors", part, day, day + timedelta(days=1), row["count"])

    parts() returns the names as non-empty strings; repeats are dropped. Returning none is
    an error. It runs at every ingest, so take the names from pipeline.config or a constant in the
    module, never from the network. If it raises, the source becomes one job that tries
    parts() again, so the reason is recorded. If that second try works, every part is
    fetched in that one job, and one bad part then loses them all.
    A part's name is stored on its job and shown in logs and errors: never put a key in it.
    Two parts must not yield the same metric and entity.
    MAX_PARALLEL limits jobs, not requests per second. For a site with a rate limit, also
    pause between requests in fetch: with 2 jobs at once, each may use half the rate.

Rules for the observations
    metric          snake_case, with the unit when it is not obvious: close_usd, page_views.
                    When lengths can differ, say which: revenue_quarter_usd, revenue_ytd_usd.
    entity          The ticker when the value is about a company itself. Otherwise the
                    source's own name for the thing: a chokepoint, an article title, "US".
                    Tickers, CIKs and article titles come from pipeline.config.load_companies().
    observed_date   The date the value describes. For a period, its last day.
    available_date  The date the public could first know this value; never earlier than
                    observed_date. Use the source's own date if it has one (an SEC filing
                    date). Otherwise add the usual publication lag and explain it in the
                    module docstring; when unsure, choose the later date. A wrong early
                    date silently corrupts every backtest, and correcting it later does not
                    remove the early row. Never derive it from today's date: every run would
                    then add a version.
    value           A finite number. Skip missing values; never yield NaN or 0 for them.
                    Round away float noise (Yahoo prices), or each run looks like a revision.
                    Skip periods that have not finished, such as today's partial price.

Rules for revised values (store.py does the work)
    If the source publishes several versions of one value, such as a figure restated in
    a later filing, yield all of them in the same fetch, each with its own available_date.
    If the source silently changes a value, just yield the new one with the usual
    available_date. The store sees the difference, keeps the old version, and records the
    new one as available from today.
    If the source rescales its whole history, as adjusted prices are at every dividend,
    yield the full history whatever start is, or old and new scales mix in one series.
    Yielding the same metric, entity and both dates twice with different values is an error.

Errors and retries
    Let exceptions escape. The queue records the reason and retries with a growing delay,
    and nothing from the failed attempt is kept. Other parts and sources are not affected.
    Never return part of the data as if it were all of it: raise instead.
    Always set a network timeout: a hung request holds its worker forever.
    fetch may run again for the same range at any time, so it must not change anything
    outside itself.

Try a connector without the database:

    uv run python -c "
    from datetime import date
    from pipeline.connectors.yahoo import fetch
    print(next(iter(fetch(date(2024, 1, 1), date(2024, 1, 31)))))"
'''

import importlib
import os
import pkgutil
from datetime import date
from types import ModuleType
from typing import NamedTuple


DEFAULT_MAX_PARALLEL = 2  # polite to a public website, and still shares the work


class Observation(NamedTuple):
    metric: str
    entity: str
    observed_date: date
    available_date: date
    value: float


def names() -> list[str]:
    """Every source name. Nothing is imported, so one broken module cannot hide the others."""
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if not m.name.startswith("_"))


def load(source: str) -> ModuleType:
    return importlib.import_module(f"{__name__}.{source}")


def parts(module: ModuleType) -> list[str | None]:
    """The parts to make one job each for. [None] means the source is not split."""
    if not hasattr(module, "parts"):
        return [None]
    found = list(dict.fromkeys(module.parts()))
    if not found or not all(isinstance(part, str) and part for part in found):
        raise ValueError(f"parts() must return one or more non-empty strings, got {found!r:.200}")
    return found


def max_parallel(source: str) -> int:
    """Never below 1, or the source's jobs would wait forever."""
    try:
        return max(1, int(getattr(load(source), "MAX_PARALLEL", DEFAULT_MAX_PARALLEL)))
    except Exception:  # it does not load; its job will record why
        return DEFAULT_MAX_PARALLEL


def missing_env(module: ModuleType) -> list[str]:
    return [name for name in getattr(module, "REQUIRED_ENV", ()) if not os.environ.get(name)]
