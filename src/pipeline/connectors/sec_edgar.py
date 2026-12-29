"""Revenue, net income and inventory as filed with the SEC (data.sec.gov company facts).

Entity: the ticker. Metrics, all in US dollars:
    revenue_quarter_usd    revenue_6_months_usd    revenue_9_months_usd    revenue_12_months_usd
    net_income_quarter_usd ... the same four lengths
    inventory_usd          a balance on the last day of the period, so it has no length
The length is worked out from the first and last day of the period, because quarterly and
year-to-date figures share an end date and a filing. Things to know before comparing:
  - The fourth quarter is usually only in the 12-month figure. It is not calculated here.
  - "12 months" need not be a fiscal year: Amazon also reports the trailing 12 months
    each quarter. Costco's periods are 12, 24 and 36 weeks, and its fourth quarter is 16 or 17.
  - Other lengths are left out, such as the one-month and four-month periods FedEx filed
    when it moved its fiscal year in 2026.
  - ZIM is a foreign issuer. Only its annual 20-F figures are in this data set; its
    quarterly 6-K reports carry no machine-readable numbers.
  - FedEx and Expeditors report no inventory, UPS only once a year, Matson not since 2013.

available_date: the filing date. A filing accepted after 17:30 New York time gets the next
business day's date, but one accepted at 17:00 is dated the same day, after the market has
closed: trade on the day after. Headline numbers often come out earlier in a press release,
which this data set does not hold, so the date is late rather than early.

Every filing's version is kept. A figure is repeated as a comparison in later filings, so
one quarter normally has several rows: same observed_date, later available_date.

Companies use different tags, and change them. CONCEPTS lists them best first. A lower
tier, which means something slightly different (sales without membership fees, profit
including minority owners), is used for a period only until a better tier has reported it.
Otherwise Walmart's net income would appear to be revised every quarter.
"""

import json
import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

from pipeline.config import load_companies
from pipeline.connectors import Observation
from pipeline.connectors._http import USER_AGENT, get

# Name: tiers of tags, best first. Tags in one tier mean the same; the first one wins.
CONCEPTS = {
    "revenue": [
        ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractsWithCustomers"],
        ["SalesRevenueNet"],
    ],
    "net_income": [["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent"], ["NetIncomeLossAvailableToCommonStockholdersBasic"], ["ProfitLoss"]],
    "inventory": [["InventoryNet"], ["InventoryFinishedGoodsNetOfReserves", "Inventories"]],
}
STALE_AFTER = timedelta(days=500)  # ZIM reports once a year, a few months after it ends
LENGTHS = [  # days, wide enough for Costco's 12 to 17 week quarters and for 53-week years
    (80, 119, "quarter"),
    (160, 190, "6_months"),
    (250, 285, "9_months"),
    (350, 380, "12_months"),
]


def parts() -> list[str]:
    return [company.ticker for company in load_companies()]


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    cik = next(company.cik for company in load_companies() if company.ticker == part)
    # The SEC allows 10 requests a second. Two jobs at once make at most 4. It has no date
    # filter: one request returns the company's whole history, and we keep what was asked for.
    body = get(
        f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
        pause=0.5,
        user_agent=f"{USER_AGENT} {os.environ.get('SEC_CONTACT', '')}".strip(),
    )
    observations = parse(body, part)
    newest = max(o.observed_date for o in observations)
    if newest < datetime.now(UTC).date() - STALE_AFTER:
        raise ValueError(f"{part}: figures stop at {newest}")
    yield from (o for o in observations if start <= o.observed_date <= end)


def parse(body: bytes, ticker: str) -> list[Observation]:
    facts = json.loads(body)["facts"]
    tags = facts.get("us-gaap", {}) | facts.get("ifrs-full", {})
    found = {name: _versions(tags, name, tiers, ticker) for name, tiers in CONCEPTS.items()}

    # If a company moves to a tag we do not know, its series would just stop. Say so instead.
    if not found["revenue"] or not found["net_income"]:
        raise ValueError(f"{ticker}: no revenue or no net income under the known tags")
    newest = {name: max(o.observed_date for o in found[name]) for name in ("revenue", "net_income")}
    if abs(newest["revenue"] - newest["net_income"]) > timedelta(days=100):
        raise ValueError(f"{ticker}: revenue and net income end at different dates, a tag may have changed: {newest}")
    return [o for versions in found.values() for o in versions]


def _versions(tags: dict, name: str, tiers: list[list[str]], ticker: str) -> list[Observation]:
    facts = [
        (fact["filed"], tier, order, fact)
        for tier, names in enumerate(tiers)
        for order, tag in enumerate(names)
        for fact in tags.get(tag, {}).get("units", {}).get("USD", [])
        if not fact["form"].endswith("14A")  # proxy statements repeat old figures, rounded
    ]
    best_tier: dict[tuple, int] = {}
    versions: dict[tuple, Observation] = {}
    for filed, tier, _, fact in sorted(facts, key=lambda f: f[:3]):
        metric = _metric(name, fact)
        period = (fact.get("start"), fact["end"])
        if metric is None or tier > best_tier.get(period, tier):
            continue
        best_tier[period] = tier
        versions.setdefault(
            (metric, fact["end"], filed),
            Observation(metric, ticker, date.fromisoformat(fact["end"]), date.fromisoformat(filed), fact["val"]),
        )
    return list(versions.values())


def _metric(name: str, fact: dict) -> str | None:
    if "start" not in fact:
        return f"{name}_usd"
    days = (date.fromisoformat(fact["end"]) - date.fromisoformat(fact["start"])).days + 1
    return next((f"{name}_{label}_usd" for low, high, label in LENGTHS if low <= days <= high), None)
