# 2. From files to one table

Previous: [One script, one file](01-one-script.md) | [Course overview](README.md) | Next:
[Two dates for every value](03-two-dates.md)

## The problem

Files gave us duplicates and half-written data, so we move to a database. Postgres is a program that keeps data in
*tables* and enforces rules about them. Now you must decide what the tables look like.

The sources do not agree on a shape. Yahoo has a price and a volume for each ticker. PortWatch has 14 numbers for each
strait. Wikipedia has page views for each article. The US Census Bureau has one number for the whole country, four
times a year. Next month you will add a source nobody has thought of yet. Each time you should not have to redesign
the database.

## What this code does about it

Look past the differences and every source says the same kind of sentence: *this thing had this value on this day*. So
there is one table of values, `observations`, in [001_observations.sql](../../migrations/001_observations.sql). In
Python the same sentence is [`Observation`](../../src/pipeline/connectors/__init__.py): a metric, an entity, two dates
and a value. The metric is what was measured (`close_usd`), and the entity is what it was measured for (`AMZN`).
Lesson 3 explains why there are two dates.

The names sit in a second table, `series`, with one row for each combination of source, metric and entity. A value
carries only the 4-byte number of its series. Writing every fact once and referring to it is called *normalisation*.
With 3.7 million values and 1,402 series, the name "portwatch_ports, port_calls_general_cargo, port664" is stored once
instead of 2,909 times.

Three rules protect the data, and Postgres enforces them whatever a program does:

- The *primary key* names the columns that identify a row, and no two rows may share them. For `observations` it is
  `(series_id, observed_date, available_date)`. The duplicates of lesson 1 are now impossible.
- The *foreign key* `REFERENCES series` means that a value cannot belong to a series that does not exist.
- The `CHECK` rules refuse a value that is not a finite number, or that was published before the day it describes.

The table changes over time, and your copy must change the same way as everyone else's. Each change is a numbered file
in `migrations/`, and [`migrate`](../../src/pipeline/db.py) runs each file once and remembers which it has run. That
is a *migration*.

One thing did not fit. A storm has a name, a start, an end and a list of ports. Forcing it into "one value on one day"
would have bent the table for everybody, so it has a table of its own, `disruptions`, in
[004_disruptions.sql](../../migrations/004_disruptions.sql).

## What was rejected

**One table per source.** It reads naturally at first. But then a new source needs a migration, and saving, revising
and checking data must be written once per table. Here [`save`](../../src/pipeline/store.py) is written once and
serves all seven sources.

**One wide table** with a column for every metric. Most cells would be empty, because a price has no ship count, and
each new metric would change the table.

**A JSON column** that accepts anything. It accepts wrong things too, and the database can no longer check them for
you.

The narrow table has a price. To see close and volume side by side you must combine two series, which is what `pivot`
does in [`daily`](../../src/pipeline/analysis/read.py). If you always read all 21 numbers of a port together, a wide
table would be smaller and faster.

## Exercise

How much does the `series` table save? [one_table.py](exercises/one_table.py) stores the same 200,000 values both
ways.

```bash
uv run python docs/course/exercises/one_table.py
```

```text
observations 200,000 rows, 102 bytes per row with its index
flat         200,000 rows, 196 bytes per row with its index
```

The names cost about 94 bytes on every row, once in the table and once in its index. For 3.7 million rows that is
about 350 MB, more than the whole real table takes today:

```bash
docker compose exec postgres psql -U pipeline -d pipeline -c "SELECT pg_size_pretty(pg_total_relation_size('observations')) AS size, count(*) AS rows FROM observations"
```

```text
  size  |  rows
--------+---------
 327 MB | 3725919
(1 row)
```

Now try to break a rule, in the practice database that the script left behind. This asks Postgres to store a value
published before the day it describes:

```bash
docker compose exec postgres psql -U pipeline -d course -c "INSERT INTO observations (series_id, observed_date, available_date, value) VALUES (1, '2024-03-02', '2024-03-01', 5)"
```

```text
ERROR:  new row for relation "observations" violates check constraint "observations_check"
```

## Questions

1. You want to add the daily price of oil from a new source. Which tables change?
2. Why is the check on dates in the database, and not only in the Python code?
3. When would you choose the wide table?

<details>
<summary>Answers</summary>

1. No table changes its shape. You add one connector file, and its first run adds one row to `series` and its values
   to `observations`.
2. Python code changes, and several programs can write to the database. A rule in the table holds for all of them,
   including the one you write in a hurry.
3. When the set of columns is fixed, nearly every cell has a value, and you nearly always read the columns together.

</details>

Previous: [One script, one file](01-one-script.md) | [Course overview](README.md) | Next:
[Two dates for every value](03-two-dates.md)
