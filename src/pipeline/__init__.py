"""Collects alternative data into Postgres. How one ingestion flows through the code:

    cli.py  ->  queue.py  ->  worker.py  ->  connectors/<source>.py  ->  store.py

`cli` enqueues a job per source, `worker` claims it from `queue`, runs the source's
connector, and `store` writes what the connector yields. `db` connects and migrates.
"""
