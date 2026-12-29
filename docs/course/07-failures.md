# 7. When a worker dies, or only seems to

Previous: [Work that takes a quarter of an hour](06-a-queue.md) | [Course overview](README.md) | Next:
[Other people's servers](08-other-peoples-servers.md)

## The problem

A worker claims a job, and you close the laptop. Or the network fails, or the program crashes. The job is marked
`running`, and nobody is running it. If you wait for the worker you may wait forever. If you give the job away at
once, you take it from workers that are only slow.

There is no way out by looking harder. From outside, a dead worker and a slow one look the same: both are silent.

## What this code does about it

### Errors that are reported

If a job raises an error, [`fail`](../../src/pipeline/queue.py) stores the reason and puts the job back in the queue.
Trying again at once would hit the same broken server, so the wait doubles each time: 15, 30, then 60 seconds. That is
*backoff*. After 4 attempts the job is `failed` for good and waits for a person. Nothing it fetched is kept.

### Workers that go silent

A claim is a *lease*: it is only valid until `lease_expires_at`, 60 seconds ahead. While a worker is busy, a second
thread extends the lease every 20 seconds, in [`_keep_lease`](../../src/pipeline/worker.py). Such a regular "still
here" is a *heartbeat*. If the worker dies, the heartbeat stops and the lease runs out. The next worker that looks for
work puts the job back, in [`_requeue_abandoned`](../../src/pipeline/queue.py).

The length of the lease is a compromise. Short means that dead workers are replaced quickly, but a slow moment is
mistaken for death. Long means the opposite.

### Workers that come back from the dead

Because dead and slow look the same, a lease will sometimes be taken from a worker that is alive.

This is a true story from a design that was considered for this project and rejected. In that design a worker saved
its data first and then reported the job as done, in two separate steps. Worker A claimed a job, downloaded the data
and froze, as a laptop does when it sleeps. Its lease ran out. Worker B took the job, downloaded newer data, saved it
and finished. Then A woke up. It did not know that any time had passed. It saved its old data over B's newer data, and
only then learned that the job was no longer its own. The damage was done.

Checking the lease before saving does not help. A can freeze between the check and the save.

Two things together solve it. First, every claim raises the number `attempts`, so A holds "job 7, attempt 1" while the
table says "attempt 2". A number that exposes an outdated owner is a *fencing token*.
[`complete`](../../src/pipeline/queue.py) marks the job as done only if the attempt still matches, and raises
[`LeaseLost`](../../src/pipeline/queue.py) if it does not.

Second, saving the data and finishing the job happen in one transaction, in
[`run_next`](../../src/pipeline/worker.py). They are *atomic*: both happen or neither does. So when `complete` refuses
A, the data that A has just saved is undone with it.

This is the reason for keeping the queue in the same database as the data. With two systems, no transaction covers
both.

## What was rejected

**A longer lease.** It makes the story rarer, not impossible, and rare faults are the hardest to find.

**Exactly-once execution.** Many people ask for it, and no queue can promise it when workers may freeze. What you can
promise is that a job may *run* twice but *counts* once. Lesson 4 made repeating harmless, and the fencing token
decides which run counts.

**Retrying forever.** A misspelled ticker does not get better on the tenth try. Four attempts cover a short outage.
After that the reason is stored for a person to read.

## Exercise

[frozen_worker.py](exercises/frozen_worker.py) plays the story in both designs. B's newer value is 105 and A's old
value is 100.

```bash
uv run python docs/course/exercises/frozen_worker.py
```

```text
B saved: 105.0
rejected design, after A woke up: 100.0
this design, A is refused: job 2 was handed to another worker
this design, after A woke up: 105.0
```

Then kill a real process. This test starts a worker, kills it in the middle of a job and starts another. It uses its
own test database and no network.

```bash
uv run pytest -q tests/foundation/test_jobs.py -k "killed or lost_its_lease"
```

```text
2 passed, 9 deselected in 1.92s
```

## Questions

1. What happens to a job if its worker is alive, but the database cannot be reached for two minutes?
2. Ctrl-C hands a job back at once instead of after 60 seconds. Which line does this?
3. Suppose that saving data also sent an email. Which of the guarantees above would break?

<details>
<summary>Answers</summary>

1. The heartbeat cannot extend the lease, so the lease runs out. When the database is back, another worker may take
   the job. If the first worker's connection broke, its transaction is undone. If the connection survived, `complete`
   refuses it once another worker has claimed the job. Either way nothing is saved twice.
2. `except BaseException` in `run_next`. Ctrl-C is not an ordinary `Exception`, so catching only that would let the
   job wait for its lease to run out.
3. A transaction cannot take back an email. A worker that is refused at the end has already sent it. The usual cure is
   to store "send this email" as a row in the same transaction, and let another worker send it.

</details>

Previous: [Work that takes a quarter of an hour](06-a-queue.md) | [Course overview](README.md) | Next:
[Other people's servers](08-other-peoples-servers.md)
