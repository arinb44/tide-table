# 5. Finding rows fast

Previous: [Running it twice](04-running-it-twice.md) | [Course overview](README.md) | Next:
[Work that takes a quarter of an hour](06-a-queue.md)

## The problem

`observations` has 3.7 million rows. To draw one share price for one year you need about 250 of them. Reading all 3.7
million to find 250 is called a *sequential scan*. It works, and it gets slower with every row you add, for questions
that have nothing to do with those rows.

## What this code does about it

An *index* is a second, sorted copy of some columns, with a pointer from each entry to its row. It works like the
index of a book: you find the word in a sorted list and go straight to the page. Postgres creates one for every
primary key.

So the order of the columns in the primary key matters. In
[001_observations.sql](../../migrations/001_observations.sql) it is `(series_id, observed_date, available_date)`. The
index is sorted by series, then by day, then by version. "Series 7, from January on" is one unbroken stretch of it,
and the newest version of a day is the last entry for that day. One index protects against duplicates and answers
nearly every question the project asks.

An index is not free. This one takes 112 MB beside 215 MB of table, and every insert must update it. That is why there
is no second index here.

The `jobs` table of the next lesson shows a cheaper kind. Its indexes `jobs_queued` and `jobs_running` in
[002_jobs.sql](../../migrations/002_jobs.sql) are *partial indexes*: they contain only the rows that match a
condition. Thousands of finished jobs can pile up, and the index of waiting jobs stays tiny.

### Who decides whether the index is used?

You write what you want, and Postgres chooses how to get it. The recipe it chooses is the *query plan*, and `EXPLAIN`
shows it. To choose, it estimates how many rows each step will give, from *statistics*: a small summary of each table
that a background task (or the command `ANALYZE`) refreshes from time to time. If the estimate is wrong, the recipe
can be terrible.

### A true story: the slow second source

The first version of `save` looked for corrections with a plain join: take the incoming rows, join them to the stored
ones, keep those that differ. All tests passed. They used fresh, nearly empty tables.

Then a second source was added to a database that already held a large first one. The statistics had never seen the
new source's name. So Postgres estimated that the join would give 1 row, when there were thousands. For one row, the
simplest recipe is best: for each row on the left, look through everything on the right. With thousands of rows on
both sides the work is thousands times thousands. Such work is called *quadratic*: double the data, and it takes four
times as long.

The fix in [`save`](../../src/pipeline/store.py) is `CROSS JOIN LATERAL (... LIMIT 1)`. It says: for each incoming
row, look up the newest stored version. The primary key answers each lookup, and Postgres has no worse recipe to
choose. The test `test_a_new_source_loads_fast_after_a_big_one` in
[test_store.py](../../tests/foundation/test_store.py) now builds the situation on purpose.

The lesson is about tests as much as about plans. A test on an empty database proves that the answer is right. It says
nothing about how the answer is found when there is data.

## What was rejected

**An index on every column.** Each would speed up some question nobody asks, and slow down every insert.

**Running `ANALYZE` before each save.** It would have hidden this case. But it takes time on a large table, and the
query would still depend on an estimate. A query whose good plan does not depend on statistics is safer. `save` does
analyse its own small temporary table, because that is cheap.

**A special time-series database.** They are good at this kind of data. But one index scan here takes less than a
millisecond, and a second database is a second thing to run, back up and learn.

## Exercise

First only read. Ask your real database for one series, with the plan and the real row counts. (Series 7 is one number
of one strait here. In your database it may be another one, with a different row count.)

```bash
docker compose exec postgres psql -U pipeline -d pipeline -c "EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF) SELECT observed_date, value FROM observations WHERE series_id = 7 AND observed_date >= '2026-01-01'"
```

```text
 Index Scan using observations_pkey on observations (actual rows=354 loops=1)
   Index Cond: ((series_id = 7) AND (observed_date >= '2026-01-01'::date))
 Planning Time: 0.401 ms
 Execution Time: 0.222 ms
```

Now a question that the index cannot help with, because it is not sorted by value:

```bash
docker compose exec postgres psql -U pipeline -d pipeline -c "EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF) SELECT observed_date, value FROM observations WHERE value = 45"
```

```text
 Gather (actual rows=4783 loops=1)
   Workers Planned: 2
   Workers Launched: 2
   ->  Parallel Seq Scan on observations (actual rows=1594 loops=3)
         Filter: (value = '45'::double precision)
         Rows Removed by Filter: 1240379
 Planning Time: 0.204 ms
 Execution Time: 37.329 ms
```

Three processes read the whole table and threw away 1,240,379 rows each. It took about 170 times as long, and it still
took only 37 milliseconds. Remember that number for lesson 12.

Then live through the story. [old_statistics.py](exercises/old_statistics.py) loads a large source, refreshes the
statistics, adds new sources, and asks for corrections in both ways. It takes about 15 seconds.

```bash
uv run python docs/course/exercises/old_statistics.py
```

```text
1000 rows: plain join 0.533 s, lookups 0.001 s
2000 rows: plain join 2.123 s, lookups 0.002 s
4000 rows: plain join 9.315 s, lookups 0.004 s
4000 rows, new statistics: plain join 0.005 s
```

Each doubling makes the plain join about four times slower. PortWatch's straits have 1.1 million rows. The last line
is the same query on the same data, after Postgres learned the new names.

## Questions

1. Could the primary key's index quickly find all values of all series on one day?
2. At four times the time for twice the rows, how long would the plain join need for 32,000 rows?
3. Why did the author of the slow query not notice?

<details>
<summary>Answers</summary>

1. No. It is sorted by series first, so one day is scattered over 1,402 places. That is like finding everyone with the
   first name Anna in a phone book sorted by surname. If that question became common, it would justify a second index
   on `observed_date`.
2. 32,000 is three doublings from 4,000, so 4 × 4 × 4 = 64 times 9.3 seconds, or about 10 minutes.
3. The answer was correct, and in every test the tables were small or new. Only the combination of a large old source,
   a new name and old statistics was slow. That is exactly what happens in real use, and never in a clean test.

</details>

Previous: [Running it twice](04-running-it-twice.md) | [Course overview](README.md) | Next:
[Work that takes a quarter of an hour](06-a-queue.md)
