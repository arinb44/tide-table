"""Writes demo/data.json: the results behind the price matrix, for the static page beside it.

    uv run python demo/export.py

Only results of our own calculation leave the database: ranges in percent, hit rates and skill. No
price and no daily return is written, because Yahoo's terms do not allow passing its data on.
"""

import json
from pathlib import Path

import pandas as pd

from pipeline.analysis import forecast
from pipeline.config import load_companies
from pipeline.db import connect


def clean(value, digits: int = 4):
    return None if pd.isna(value) else round(float(value), digits)


def export(result: dict) -> dict:
    companies = load_companies()
    industry = {company.ticker: company.industry for company in companies}
    title = {company.ticker: company.wikipedia_articles[0].split(" (")[0] for company in companies}
    forecasts = result["forecasts"].set_index(["name", "horizon"])
    scores = result["scores"].set_index(["name", "horizon"])
    locked = forecast.score(result["predictions"], locked=True).set_index(["name", "horizon"])

    past = result["predictions"].dropna(subset=["actual"]).join(forecasts["uses_model"], on=["name", "horizon"])
    low, high = (past[side].where(past["uses_model"], past[f"{side}_unchanged"]) for side in ("low", "high"))
    past = past.assign(inside=past["actual"].between(low, high), year=past["date"].dt.year)
    years = past.groupby(["name", "horizon", "year"])["inside"].agg(["mean", "size"])

    names = []
    for group in dict.fromkeys(industry.values()):
        names += [group, *(ticker for ticker in industry if industry[ticker] == group)]
    cells = []
    for name in names:
        for horizon in forecast.HORIZONS:
            now, before = forecasts.loc[(name, horizon)], scores.loc[(name, horizon)]
            after = locked.loc[(name, horizon)] if (name, horizon) in locked.index else {}
            cells.append({
                "name": name, "days": int(horizon),
                "low": clean(now["low"] / now["last"] - 1), "high": clean(now["high"] / now["last"] - 1), "uses_model": bool(now["uses_model"]),
                "before": {"inside": clean(before["coverage"]), "skill": clean(before["skill"]), "samples": int(before["separate_samples"])},
                "after": {"inside": clean(after["coverage"]), "skill": clean(after["skill"]), "samples": int(after["separate_samples"])} if len(after) else None,
                "years": [[int(year), clean(row["mean"], 3), int(row["size"])] for year, row in years.loc[(name, horizon)].iterrows()],
            })
    return {
        "as_of": f"{result['forecasts']['as_of'].max():%Y-%m-%d}",
        "names": [{"name": name, "title": title.get(name), "industry": industry.get(name)} for name in names],
        "cells": cells,
    }


if __name__ == "__main__":
    with connect() as conn:
        conn.read_only = True
        data = export(forecast.price_matrix(conn))
    path = Path(__file__).with_name("data.json")
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False))
    print(f"{path.name}: {len(data['cells'])} cells, {path.stat().st_size / 1000:.0f} kB, as of {data['as_of']}")
