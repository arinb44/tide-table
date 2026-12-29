"""The state of the data: how fresh each source is, and which jobs failed."""

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from pipeline.analysis import read
from pipeline.connectors import census, imf_prices, portwatch, portwatch_ports, sec_edgar, world_bank_prices, yahoo, yahoo_futures
from pipeline.dashboard import common

# How old each source's newest day may be before something is wrong. Mostly the connectors' own limits.
LIMITS = {
    "yahoo": yahoo.LONGEST_GAP, "sec_edgar": sec_edgar.STALE_AFTER, "census": census.STALE_AFTER,
    "wikipedia": timedelta(days=5), "portwatch": portwatch.LATEST, "portwatch_ports": portwatch_ports.LATEST,
    "yahoo_futures": yahoo_futures.LONGEST_GAP, "imf_prices": imf_prices.STALE_AFTER, "world_bank_prices": world_bank_prices.STALE_AFTER,
    "comtrade": timedelta(days=800),  # a year, and the 14 months that the slower importers need to report it
}
WHAT = {
    "yahoo": "Stock prices", "sec_edgar": "Company filings", "census": "Online retail sales",
    "wikipedia": "Page views", "portwatch": "Ships at chokepoints", "portwatch_ports": "Ships at ports",
    "yahoo_futures": "Futures prices", "imf_prices": "Monthly commodity prices", "world_bank_prices": "Monthly fertilizer prices",
    "comtrade": "Trade between countries",
}

common.start("State of the data", "Is everything here, and is it up to date?")
fresh, jobs = common.query(read.freshness), common.query(read.jobs)
today = pd.Timestamp(date.today())
# A pair such as CHL>CHN may simply have stopped trading. Late is an importer that reports nothing new.
fresh = fresh.assign(entity=fresh["entity"].where(fresh["source"] != "comtrade", fresh["entity"].str.split(">").str[-1])).groupby(
    ["source", "entity"], as_index=False)["observed_date"].max()
rows = []
for source in sorted(LIMITS.keys() | set(fresh["source"]) | set(jobs["source"])):
    days, runs = fresh[fresh["source"] == source], jobs[jobs["source"] == source]
    limit = LIMITS.get(source, timedelta(days=30))
    newest = None if days.empty else days["observed_date"].max()
    late = list(days.loc[today - days["observed_date"] > limit, "entity"])
    failed = int((runs["status"] == "failed").sum())
    if newest is None:
        state = "○ Not loaded"
    elif source.startswith("portwatch") and common.is_paused(newest, limit.days):
        state = "◆ Paused by the IMF"
    elif failed or late:
        state = "▲ Failed jobs" if failed else "▲ Late"
    else:
        state = "● Up to date"
    rows.append({
        "source": source, "what": WHAT.get(source, source), "state": state, "latest_day": newest,
        "age_days": None if newest is None else (today - newest).days, "limit_days": limit.days,
        "late_parts": ", ".join(late), "failed_jobs": failed, "last_success": runs["last_success"].max() if len(runs) else None,
    })
table = pd.DataFrame(rows)
good = (table["state"] == "● Up to date").sum()
for column, label, value in zip(st.columns(3), ("Sources up to date", "Sources that need a look", "Failed jobs"),
                                (f"{good} of {len(table)}", len(table) - good, int(table["failed_jobs"].sum()))):
    column.metric(label, value)
if table["state"].eq("◆ Paused by the IMF").any():
    st.warning(common.PAUSE)
else:
    st.info(common.PAUSE)
common.show_table(
    "Sources", table,
    "Age counts from the newest day that a source describes, not from the last download, because sources publish with a delay."
    " “Late” means older than that source's limit. Filings may be up to 500 days old, because ZIM files once a year.",
    *LIMITS, as_of=table["latest_day"].max(),
    source="Source", what="What", state="State", latest_day=st.column_config.DateColumn("Latest day"), age_days="Age, days",
    limit_days="Limit, days", late_parts="Late parts", failed_jobs="Failed jobs",
    last_success=st.column_config.DatetimeColumn("Last successful job", format="YYYY-MM-DD HH:mm"),
)

st.header("Jobs that need a look")
problems = jobs[jobs["status"] != "succeeded"]
if problems.empty:
    st.success("The latest job of every part of every source succeeded.", icon=":material/check_circle:")
else:
    # Only the last line of an error: that is the reason, the rest is where in the code it happened.
    reason = problems["last_error"].map(lambda text: text.strip().splitlines()[-1] if text and text.strip() else "")
    common.show_table(
        "Jobs that are not finished", problems.assign(last_error=reason), "Try a source again with: uv run pipeline ingest <source>",
        *LIMITS, as_of=today, source="Source", part="Part", status="Status", attempts="Attempts", created_at="Created",
        last_error="Reason", last_success="Last success",
    )
