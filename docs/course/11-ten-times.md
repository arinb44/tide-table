# 11. Ten times the data

Previous: [Knowing that it works](10-monitoring.md) | [Course overview](README.md) | Next:
[A thousand times, or not at all](12-a-thousand-times.md)

## The problem

The system of lessons 1 to 10 is the one in this repository. It holds 3.7 million rows. Suppose you follow 400 ports
and 190 articles, and the table grows to 37 million rows. What breaks first?

The tempting answer is "the table is too big, so cut it up". Check that before you do it.

## What this code does about it

One table, not cut up. **Partitioning is not built here.** This lesson explains what it is, what it would bring, and
why it is absent.

### What ten times looks like

A row takes 92 bytes with its index, so 37 million rows are about 3.4 GB. The numbers come from the exercise of
[lesson 12](12-a-thousand-times.md).

| Part | Now | Ten times | Does it break? |
|---|---|---|---|
| One series for one year | under 1 ms | about the same | No. The index goes one step deeper at most |
| Reading the whole table | 0.04 s | about 0.4 s | No |
| All lead-lag tests | 1.2 s | about 12 s, if ten times as many series are tested | Almost. Time to save the results in a table |
| Loading all ports once | 10 minutes | 100 minutes | Slow, but it happens once |
| Disk | 0.3 GB | 3.4 GB | No |

So the first thing to change at ten times is the analysis, which should run once after each load and store its
results. The table can stay as it is.

### What partitioning is

A *partitioned* table looks like one table and is stored as several, the partitions. Each holds the rows of one range,
for example one year. If a question names the year, Postgres opens only that partition. This is *pruning*.

It brings two things. Questions about one range read less. And old data can be removed by dropping a whole partition,
which takes no time, where `DELETE` must visit every row and leave space to be cleaned up later.

It costs something too. The column that decides the partition must be part of the primary key. Somebody must create
next year's partition before January. And a question that does not name the year must look into every partition.

### When it would be needed here

Look at how the data is read. The analysis nearly always asks for one metric over *all* years, because a longer
history makes a better test. Cut by year, each of those questions would open eight partitions in place of one index.
That is slower, as the exercise shows.

Partitioning by year would start to pay under one of these conditions:

- Old years are deleted regularly. This project never deletes: history is the point.
- The indexes no longer fit in memory. The index is 112 MB now. At ten times it is 1.1 GB, which fits in any laptop.
  At 100 times it is 11 GB, and then it is worth measuring.
- Postgres's cleaning (`VACUUM`) or a backup of the table takes hours. That also points to 100 times or more: about
  370 million rows and 34 GB.

If the table had to be cut for these reasons, the partition key would follow the way it is read. Ranges of `series_id`
would suit this project better than years, because each question names its series.

## What was rejected

**Partitioning now, to be ready.** The main argument is "it is hard to change later". It is some work: create the
partitioned table, copy the rows, swap the names. For 3.7 million rows the copy takes seconds. Doing it now means
paying in every question for a benefit that may never come.

**An extension for time series** such as TimescaleDB, which partitions and compresses by itself. A good next step at
100 times. Today it would be a dependency without a problem.

**More indexes.** Each index must be updated at every insert, so one logical write becomes several real ones. This is
*write amplification*. At ten times the data, loading would feel it first.

## Exercise

[partitions.py](exercises/partitions.py) stores 584,400 rows twice, in one table and cut into eight years. It counts
how many pages (blocks of 8 kB) Postgres must look at.

```bash
uv run python docs/course/exercises/partitions.py
```

```text
all series, one year: one table 4298 pages, cut into years 539 pages
one series, all years: one table 37 pages, cut into years 48 pages
remove 2019: DELETE 22 ms, DROP 2 ms
```

The first line is the case that partitioning is made for: eight times less to read. The second line is what this
project does all day, and it got worse by about a third. The third line shows why logs are nearly always partitioned
by time.

Check that the real table is not partitioned. `r` means an ordinary table and `p` a partitioned one:

```bash
docker compose exec postgres psql -U pipeline -d pipeline -c "SELECT relname, relkind FROM pg_class WHERE relname = 'observations'"
```

```text
   relname    | relkind
--------------+---------
 observations | r
(1 row)
```

## Questions

1. Your phone company stores every call for 90 days and then must delete it. One table, or partitions?
2. Why would partitioning by ticker or port be a bad idea?
3. The table grows tenfold. Why does looking up one series hardly get slower?

<details>
<summary>Answers</summary>

1. Partitions, one per day. Each night you drop the oldest one. Deleting millions of rows from one table every night
   would be slow and leave space behind that needs cleaning.
2. There would be hundreds of tiny partitions, one more with each new entity, and Postgres spends time on planning for
   each. The primary key's index already groups the rows by series.
3. An index is a tree, and each step down chooses between hundreds of branches. Ten times the rows need at most one
   more step.

</details>

Previous: [Knowing that it works](10-monitoring.md) | [Course overview](README.md) | Next:
[A thousand times, or not at all](12-a-thousand-times.md)
