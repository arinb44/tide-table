# 6. Work that takes a quarter of an hour

Previous: [Finding rows fast](05-finding-rows.md) | [Course overview](README.md) | Next:
[When a worker dies, or only seems to](07-failures.md)

## The problem

A full load asks for 115 separate things: 40 ports, 28 straits, 19 articles, 14 share prices, 13 companies and one
spreadsheet. Most of the time is spent waiting, because we ask slowly on purpose (lesson 8). One script that does them
in a row takes about 20 minutes.

What happens if number 60 fails? A simple script stops there, and the other 55 are never asked for. You could catch
the error and go on, but then you must remember which ones failed, try those again, and perhaps run two scripts at
once to save time. Then the two must not do the same work twice.

## What this code does about it

Write the work down as data. The table `jobs` in [002_jobs.sql](../../migrations/002_jobs.sql) has one row for each
piece of work: "fetch this source, this part, from this day to that day", with a status of `queued`, `running`,
`succeeded` or `failed`. A list of work that programs take from is a *queue*. A program that takes jobs and does them
is a *worker*.

- [`enqueue`](../../src/pipeline/queue.py) adds a job.
- [`claim`](../../src/pipeline/queue.py) takes the next one that is due and marks it as running. This step is called a
  *claim*.
- [`run_next`](../../src/pipeline/worker.py) claims a job, fetches its data, saves it and marks the job as done.
- `uv run pipeline ingest --all` adds the jobs and works on them itself. `uv run pipeline worker` in other terminals
  helps.

A source is cut into *parts*, one job each: one per ticker, port or article. Each connector lists its own in a
function such as [`parts`](../../src/pipeline/connectors/yahoo.py). If one ticker is misspelled, one job fails and the
others are untouched.

The hard bit is the claim. Two workers can look at the table in the same moment and see the same waiting job. The
answer is a *lock*: while one program holds it, others cannot change that row. `claim` uses `FOR UPDATE SKIP LOCKED`.
It locks the row it picks, and other workers step over locked rows and take the next one, instead of waiting or taking
the same one. (`claim` also takes one lock for the whole step. Lesson 8 explains why.
With that lock in place, `SKIP LOCKED` is a second safety net. It would matter again with one lock per source.)

A worker without work looks again every half second, [`POLL_SECONDS`](../../src/pipeline/worker.py). That is
*polling*. It is simple, and one small query twice a second costs nothing.

## What was rejected

**A separate queue server** such as Redis or RabbitMQ. They handle far more jobs per second. But then the jobs live in
one system and the data in another, and no transaction covers both. Lesson 7 shows what that costs. A claim here takes
about 1 millisecond, and the system needs a few hundred claims a day.

**A scheduler that starts the script every night.** Useful, and you can still add one: let it run
`pipeline ingest --all`. But by itself it has no memory of what failed.

**Many threads inside one program.** That shares the waiting, but if the program dies, all the work dies with it. Jobs
in a table survive a restart of the computer.

## Exercise

[same_job_twice.py](exercises/same_job_twice.py) lets four workers take 20 jobs. The careless ones look for a job and
then mark it. The careful ones use `queue.claim`.

```bash
uv run python docs/course/exercises/same_job_twice.py
```

```text
careless: 20 jobs, 20 of them taken more than once
careful: 20 jobs, 0 of them taken more than once
```

The careless version looks correct when you read it, and it passes every test with one worker. (The 20 can be a little
lower. It depends on luck, which is the point.)

Now look at the real queue. This only reads:

```bash
docker compose exec postgres psql -U pipeline -d pipeline -c "SELECT source, count(DISTINCT part) AS parts, count(*) AS jobs, count(*) FILTER (WHERE attempts > 1) AS tried_again FROM jobs GROUP BY source ORDER BY source"
```

```text
     source      | parts | jobs | tried_again
-----------------+-------+------+-------------
 census          |     0 |    1 |           0
 portwatch       |    28 |  112 |           0
 portwatch_ports |    40 |   80 |           5
 sec_edgar       |    13 |   13 |           0
 wikipedia       |    19 |   19 |           0
 yahoo           |    14 |   14 |           0
```

Five jobs failed once and were tried again without anybody noticing. Lesson 8 tells their story. Census has no parts,
so it is one job with an empty part.

## Questions

1. Why is a job "this port, from this day to that day" and not "everything"?
2. You start four workers for a load that takes 20 minutes. Why does it not take 5?
3. What would you gain from a queue server at 10,000 jobs a second?

<details>
<summary>Answers</summary>

1. A small job fails alone, is repeated cheaply, and can be shared. But not too small: one job per port and day would
   make 116,000 jobs, and more bookkeeping than work.
2. Ports are fetched one at a time with 15 seconds between requests, so 40 ports need 10 minutes however many workers
   you have. More workers only bring the other sources forward.
3. A table that is updated 10,000 times a second needs constant cleaning, and claims here go one at a time, at about
   1,000 a second. At that rate a dedicated server earns its keep.

</details>

Previous: [Finding rows fast](05-finding-rows.md) | [Course overview](README.md) | Next:
[When a worker dies, or only seems to](07-failures.md)
