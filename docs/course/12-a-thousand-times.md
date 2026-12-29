# 12. A thousand times, or not at all

Previous: [Ten times the data](11-ten-times.md) | [Course overview](README.md)

## The problem

"Will it scale?" is a popular question, and it cannot be answered as it stands. Scale what: rows, sources, users? And
to how much? Every system has one part that gives up first, the *bottleneck*. Making any other part faster changes
nothing.

So take the numbers from your own system, multiply, and see what breaks.

## What this code does about it

It is built for 1 user and a few million rows, and it says where its limits are. Comments that begin with `shortcut:`
name a limit and the moment to change it, for example in [`claim`](../../src/pipeline/queue.py). You can list them
with `grep -rn "shortcut:" src`.

### More data

The exercise below prints this table from your database:

```text
 times           rows      disk   all ports  all articles
     1      3,725,919    0.3 GB       0.2 h         0.0 h
    10     37,259,190    3.4 GB       1.7 h         0.4 h
   100    372,591,900   34.2 GB      16.7 h         3.7 h
  1000  3,725,919,000  342.4 GB     166.7 h        36.9 h
```

The last two columns are the hours needed to ask for each port and each article once, at the pace the sources allow.
Read across the last row. 342 GB fits on one disk that costs less than a day of your work. But asking for 19,000
articles takes 37 hours, and the data is meant to be refreshed every day. The first bottleneck is the permission to
download, not the database.

- **At 100 times** no database trick helps with 17 hours of ports. You would ask the IMF for a bulk file, and
  Wikimedia offers complete dumps of its page views. On the storage side, measure and consider partitions (lesson 11).
- **At 1,000 times** the table has 3.7 billion rows. Questions that read everything take far too long: 37 milliseconds
  times 1,000 is 37 seconds, and more once the data no longer fits in memory. Analysis usually moves to column storage
  then, which keeps each column together and compresses it well, for example Parquet files read by DuckDB. Postgres
  would keep the jobs and the recent data.

### More users

One click on the shipping page costs about 0.2 seconds of computing, even when the answers come from the cache.
Suppose each person clicks every 30 seconds.

| Users | Clicks a second | Computing needed | What changes |
|---|---|---|---|
| 1 | 0.03 | almost nothing | Nothing |
| 10 | 0.3 | 7% of one core | A login, and a wider address in `.streamlit/config.toml`, since it is no longer only you |
| 100 | 3.3 | two thirds of one core | It works most of the time, and feels slow when clicks coincide |
| 1,000 | 33 | about 7 cores | Several copies of the dashboard behind a load balancer, which spreads the visitors |

Notice that the database is not in the last column. The cache means that 1,000 people with the same question cause one
heavy query in ten minutes. Each click still opens one short connection, in
[`start`](../../src/pipeline/dashboard/common.py), to check that there is data. Postgres allows 100 connections at
once by default, so with many clicks at the same moment connections are the next limit.
The cure is a *connection pool*, a small set of open connections that take turns.

After that you could add a *replica*, a second copy of the database that follows the first and only answers questions.
Then a new problem appears: the copy is a moment behind, so someone may load data and not see it.

### Bigger or more

*Vertical scaling* means a bigger machine. *Horizontal scaling* means more machines. The first changes nothing in your
design and goes surprisingly far: a rented server with 64 cores and 512 GB of memory is an ordinary product. The
second has no upper end, but every idea in this course becomes harder when the parts are on different machines. One
transaction no longer covers everything, and lesson 7 depended on it.

Workers are the exception. They share nothing but the database, so they could run on other computers once the database
accepts connections from them. Today [compose.yaml](../../compose.yaml) lets in only this computer.

### When not to scale

This database gains about 1,300 rows a day. It doubles in 8 years. No part of it is near a limit. The right amount of
scaling work is none, and that is a design decision like any other.

Scaling too early has a price that is easy to overlook. Every added part must be installed, watched, updated and
understood. It can fail, and it can disagree with the other parts. And it takes the time you needed for the hard
problem, which here was never size. It was whether the numbers are honest.

Before you scale anything, answer these in order:

1. What is slow or full, in numbers that you measured?
2. Which part is the bottleneck?
3. Can the work be avoided: a better query, a cache, fewer rows?
4. Would a bigger machine do?
5. Only then: which new part, and what will it cost to run?

## What was rejected

**Kafka, Spark, Kubernetes and the like.** Each solves a problem that starts beyond one machine. The table above says
that one machine is enough at 100 times.

**Splitting the program into services** that talk over the network. That helps many teams to work without waiting for
each other. There is one person here, and a function call cannot time out.

## Exercise

[how_big.py](exercises/how_big.py) makes the calculation for your database. It only reads.

```bash
uv run python docs/course/exercises/how_big.py
```

```text
now: 3,725,919 rows, 92 bytes each, about 1,279 new rows a day
doubles after 8 years at this pace
 times           rows      disk   all ports  all articles
     1      3,725,919    0.3 GB       0.2 h         0.0 h
    10     37,259,190    3.4 GB       1.7 h         0.4 h
   100    372,591,900   34.2 GB      16.7 h         3.7 h
  1000  3,725,919,000  342.4 GB     166.7 h        36.9 h
```

Then design something yourself, on paper. *Follow 500 companies with three numbers each (price, volume, adjusted
price) every hour the market is open, 7 hours a day, 252 days a year. The source allows one request a second, and one
request returns one company.* Work out: rows per year, disk per year, time per hourly run, and which line of
`001_observations.sql` stands in the way. Check the arithmetic with:

```bash
uv run python -c "rows = 500 * 3 * 7 * 252; print(rows, 'rows', round(rows * 92 / 1e6), 'MB', round(500 / 60, 1), 'minutes a run')"
```

```text
2646000 rows 243 MB 8.3 minutes a run
```

<details>
<summary>One possible answer</summary>

2.6 million rows and 243 MB a year are no problem for one table. A run takes 8.3 minutes and must finish within an
hour, so one worker is enough, with room for retries. Do not add workers: the source allows one request a second in
total, so set `MAX_PARALLEL = 1`.

What stands in the way is `observed_date date`. It has no hours, so seven values of one day would have the same
primary key. You would need a migration to `timestamptz`, for both date columns. That also makes `available_date` more
precise, which hourly tests need: "public today" is too vague when you act within the day.

The size was never the difficulty. The meaning of a column was.

</details>

## Questions

1. Which part of this project would you scale first if the number of *sources* grew from 7 to 700?
2. A page takes 4 seconds to load. A friend suggests a second database server. What do you ask first?
3. Look back at the requirements table in lesson 1. Which row had the largest influence on the design?

<details>
<summary>Answers</summary>

1. People, not machines. Each connector is code that breaks when its website changes, so 700 of them mean something
   breaks every day. Monitoring and a clear contract for connectors would come first. The queue and the table would
   hardly notice.
2. Where do the 4 seconds go? If 3.9 of them are spent drawing a chart in the browser, a second server saves nothing.
3. A good case can be made for "What must never happen?". The two dates, the transaction around each job, the
   connectors that refuse incomplete answers and the strict tests all follow from it. Speed and size decided very
   little.

</details>

## How to go on

Take any system you use and go through the course in order. What does it need to do? What does one row look like? What
happens if a step runs twice? How is a row found? Who does the slow work? What if they die, or come back? What may you
ask of others? Which answers are kept, and for how long? How would you know that it is broken? What breaks first at
ten times? You now have an example to compare each answer with.

Previous: [Ten times the data](11-ten-times.md) | [Course overview](README.md)
