"""Does the alternative data lead stock returns?

Read the modules in this order. Everything except reading is a plain function that takes and
returns pandas data, so any step can be run, changed and plotted in a notebook.

    read.py       simple SQL queries that return data frames
    places.py     which ports and chokepoints a company depends on, and which days to leave out
    signals.py    values as they were known on each day, turned into changes against a year ago
    returns.py    what a stock did afterwards, compared with the market
    stats.py      correlation, p-values, and the correction for running many tests
    lead_lag.py   puts these together: every company, signal and horizon
    forecast.py   the price matrix: a calculated price with a range, and how good such numbers were
    explore.py    for the dashboard: today's traffic, and any two series side by side

    from pipeline.analysis.lead_lag import report
    from pipeline.db import connect
    with connect() as conn:
        print(report(conn)["summary"])
"""
