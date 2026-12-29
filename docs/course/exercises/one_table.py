"""Lesson 2. What it costs to write the names on every row."""

from scratch import fresh

ROWS = 200  # days per series

with fresh() as conn:
    conn.execute("""
        INSERT INTO series (source, metric, entity)
        SELECT 'portwatch_ports', 'port_calls_general_cargo_' || i % 10, 'port' || 1000 + i FROM generate_series(1, 1000) i""")
    conn.execute("""
        INSERT INTO observations (series_id, observed_date, available_date, value)
        SELECT id, date '2024-01-01' + n, date '2024-01-12' + n, n FROM series, generate_series(1, %s) n""", [ROWS])
    # The same facts in one wide row each, with the same guarantees.
    conn.execute("""
        CREATE TABLE flat (source text, metric text, entity text, observed_date date, available_date date,
            value double precision, ingested_at timestamptz, PRIMARY KEY (source, metric, entity, observed_date, available_date))""")
    conn.execute("""
        INSERT INTO flat SELECT source, metric, entity, observed_date, available_date, value, ingested_at
        FROM observation_versions ORDER BY 1, 2, 3, 4""")
    for table in ("observations", "flat"):
        size, rows = conn.execute(f"SELECT pg_total_relation_size('{table}'), (SELECT count(*) FROM {table})").fetchone()
        print(f"{table:12} {rows:,} rows, {size / rows:.0f} bytes per row with its index")
