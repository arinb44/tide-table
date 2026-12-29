"""Lesson 11. One table against the same table cut into years."""

import time

from scratch import fresh

YEARS = range(2019, 2027)

with fresh() as conn:
    conn.execute("INSERT INTO series (source, metric, entity) SELECT 'example', 'm', 'E' || i FROM generate_series(1, 200) i")
    conn.execute("""
        INSERT INTO observations (series_id, observed_date, available_date, value)
        SELECT id, day, day, 1 FROM series, generate_series(date '2019-01-01', date '2026-12-31', '1 day') day ORDER BY 1, 2""")
    conn.execute("""
        CREATE TABLE by_year (LIKE observations INCLUDING DEFAULTS, PRIMARY KEY (series_id, observed_date, available_date))
        PARTITION BY RANGE (observed_date)""")
    for year in YEARS:
        conn.execute(f"CREATE TABLE year_{year} PARTITION OF by_year FOR VALUES FROM ('{year}-01-01') TO ('{year + 1}-01-01')")
    conn.execute("INSERT INTO by_year SELECT * FROM observations ORDER BY 1, 2")
    conn.execute("VACUUM ANALYZE observations, by_year")

    def pages(query: str) -> int:
        """How many 8 kB pages Postgres had to look at."""
        plan = conn.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {query}").fetchone()[0][0]["Plan"]
        return plan["Shared Hit Blocks"] + plan["Shared Read Blocks"]

    for question, where in (
        ("all series, one year", "observed_date BETWEEN '2024-01-01' AND '2024-12-31'"),
        ("one series, all years", "series_id = 7"),
    ):
        one, cut = (pages(f"SELECT sum(value) FROM {table} WHERE {where}") for table in ("observations", "by_year"))
        print(f"{question}: one table {one} pages, cut into years {cut} pages")

    begun = time.perf_counter()
    conn.execute("DELETE FROM observations WHERE observed_date < '2020-01-01'")
    middle = time.perf_counter()
    conn.execute("DROP TABLE year_2019")
    end = time.perf_counter()
    print(f"remove 2019: DELETE {1000 * (middle - begun):.0f} ms, DROP {1000 * (end - middle):.0f} ms")
