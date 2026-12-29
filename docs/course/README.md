# A system design course, told through this project

System design is deciding how the parts of a program store data, share work and survive trouble, before trouble
decides for you. This course starts with one script that writes one file. Each lesson breaks the system with a
concrete problem, then adds one idea that fixes it. By lesson 10 the result is the code in this repository. Lessons 11
and 12 ask what 10, 100 and 1,000 times the data or the users would need, using numbers from this database.

You need some Python. SQL is the language for asking a database for rows: `SELECT` names the columns, `FROM` the table,
`WHERE` the conditions, and `JOIN` lines up the rows of two tables that share a value. That is enough to start. Each new
term is explained where it first appears.

```mermaid
flowchart LR
    A[1 script, 1 file] --> B[2-3 a table with two dates]
    B --> C[4 safe to repeat] --> D[5 indexes]
    D --> E[6 a queue] --> F[7 failures] --> G[8 other people's servers]
    G --> H[9 caching] --> I[10 monitoring]
    I --> J[11 ten times] --> K[12 a thousand times, or not]
```

## Lessons

| | Lesson | Topic |
|---|---|---|
| 1 | [One script, one file](01-one-script.md) | Requirements, and estimating size |
| 2 | [From files to one table](02-one-table.md) | Data modelling |
| 3 | [Two dates for every value](03-two-dates.md) | Data modelling when facts get corrected |
| 4 | [Running it twice](04-running-it-twice.md) | Idempotency |
| 5 | [Finding rows fast](05-finding-rows.md) | Indexing and query plans |
| 6 | [Work that takes a quarter of an hour](06-a-queue.md) | Queues |
| 7 | [When a worker dies, or only seems to](07-failures.md) | Failure handling |
| 8 | [Other people's servers](08-other-peoples-servers.md) | Limits, quotas and a race |
| 9 | [Answers worth keeping](09-caching.md) | Caching |
| 10 | [Knowing that it works](10-monitoring.md) | Monitoring |
| 11 | [Ten times the data](11-ten-times.md) | Partitioning, and why it is not built here |
| 12 | [A thousand times, or not at all](12-a-thousand-times.md) | Bottlenecks, and when not to scale |

A lesson takes about half an hour. Read it with the linked files open. The code is short, and its comments say why.

## Before you start

Follow the [project's README](../../README.md) up to and including the loading of data. Then run every command from
the project's main folder, in a terminal with bash or zsh (macOS, Linux, or WSL on Windows).

The exercises are safe to repeat:

- A script in [exercises/](exercises/scratch.py) that writes anything does so in a practice database named `course`.
  It is created on the same server beside your real one, and it is emptied each time. `fresh` in
  [scratch.py](exercises/scratch.py) does this, and refuses to drop your real database.
- Everything that touches your real database only reads.
- Nothing is downloaded.

Try changing a script and running it again. When you have finished the course, remove the practice database:

```bash
uv run python docs/course/exercises/scratch.py
```

```text
removed the practice database
```

Expected results are printed below each command. Times depend on your computer, and numbers from your real database
grow with every load, so expect the same picture rather than the same digits.

## Where each term is explained

| Lesson | Terms |
|---|---|
| 1 | requirement, estimate, alternative data, ticker |
| 2 | table, primary key, foreign key, normalisation, migration |
| 3 | backtest, look-ahead, point in time |
| 4 | idempotent, transaction, upsert, dividend, split |
| 5 | index, query plan, sequential scan, statistics, quadratic, partial index |
| 6 | queue, worker, claim, lock, polling |
| 7 | lease, heartbeat, backoff, fencing token, atomic |
| 8 | rate limit, quota, circuit breaker, race condition, advisory lock |
| 9 | cache, hit, time to live, stale, invalidation |
| 10 | monitoring, freshness, silent failure, alert |
| 11 | partition, pruning, write amplification |
| 12 | bottleneck, vertical and horizontal scaling, replica, connection pool |
