# 10. Knowing that it works

Previous: [Answers worth keeping](09-caching.md) | [Course overview](README.md) | Next:
[Ten times the data](11-ten-times.md)

## The problem

The dashboard shows a chart. Is it right? The program did not crash, but that proves little. A source may have stopped
publishing three weeks ago. A download may have ended halfway.

*Monitoring* is collecting the facts that tell you whether a system does its job. The dangerous case is the *silent
failure*: something is wrong, and nothing says so.

## What this code does about it

**Turn silent failures into loud ones, at the door.** Each connector knows what a complete answer looks like and
raises an error if it does not get one. [`complete_days`](../../src/pipeline/connectors/portwatch.py) checks that
every day is there, because PortWatch has a row for each day. The
[Census connector](../../src/pipeline/connectors/census.py) refuses figures whose newest quarter is more than 200 days
old. An error becomes a failed job with a reason.

**Keep the evidence.** Every job stays in the table `jobs` with its attempts, times and `last_error`, also after it
succeeded on the second try. [`redact`](../../src/pipeline/worker.py) removes keys from the text, because error
messages often contain the web address with the key in it.

**Measure what the reader cares about.** "The worker is running" is not the question. "How old is the newest day?" is.
This is the *freshness* of the data. [`freshness`](../../src/pipeline/analysis/read.py) computes it from the data
itself, so it also catches jobs that never ran. The dashboard page "State of the data" compares it with a limit for
each source, in [`LIMITS`](../../src/pipeline/dashboard/status.py). One limit for all would not work: prices are late
after 7 days, and filings are normal after 200.

**Look in one place.** `uv run pipeline status` shows stored data, jobs and errors.

Nothing here sends you a message. A message that calls a person to act is an *alert*. One person who opens the
dashboard anyway does not need one. If others relied on the data each morning, the first alert to add would be "a
source is older than its limit".

### A true story: the average that slid on

The shipping page compares each place's average over 28 days with the same weeks a year earlier. An average needs at
least 24 of the 28 days, so that one missing day does not leave a hole.

Ports are published two days later than straits. In the shared table, the last two days of every port were empty. The
average did not stop there. It slid on for two more days, over 27 and then 26 values, because 24 were enough. So a
port was judged on a different period than the date said, while its oldest days fell out of the average. On the data
of December 2026 this made 4 of 66 places, Charleston and Honolulu among them, look "slowed" when they were normal.

No error, no failed job, and every number looked plausible. It was found by asking of a single number: which days is
this made of? Now [`smooth`](../../src/pipeline/analysis/signals.py) stops at each place's own newest day, the page
shows that day, and a test in [test_explore.py](../../tests/analysis/test_explore.py) keeps it so.

## What was rejected

**A monitoring system** such as Prometheus with Grafana. Good tools for many machines. Here they would be more to run
than the system they watch, and the facts are already in two tables.

**Filling missing days with zero or with the last value.** The chart looks nicer. But a zero says "no ships came", and
that is a different fact from "we do not know". Missing values stay missing.

**Trusting green tests.** Tests check the code against situations you thought of. Monitoring checks the system against
what the world sends.

## Exercise

First the freshness of your real data. This only reads:

```bash
docker compose exec postgres psql -U pipeline -d pipeline -c "SELECT s.source, max(o.observed_date) AS newest_day, current_date - max(o.observed_date) AS age_in_days FROM observations o JOIN series s ON s.id = o.series_id GROUP BY s.source ORDER BY age_in_days DESC"
```

```text
     source      | newest_day | age_in_days
-----------------+------------+-------------
 census          | 2026-09-30 |          88
 sec_edgar       | 2026-11-22 |          35
 portwatch_ports | 2026-12-18 |           9
 portwatch       | 2026-12-20 |           7
 yahoo           | 2026-12-24 |           3
 wikipedia       | 2026-12-26 |           1
```

Which of these is a problem? Compare them with `LIMITS`. None is: Census publishes a quarter about 50 days after it
ends, so 88 days is normal.

Now one loud failure and one silent one, in [silent_error.py](exercises/silent_error.py). A port falls from 50 ships a
day to 20 on 5 December, and its last two days are not published yet.

```bash
uv run python docs/course/exercises/silent_error.py
```

```text
loud: failed after 4 attempts, ValueError: PORT: no rows from 2024-01-01
silent: the average slides on 2026-12-20 at 33.8 ships a day
silent: the average stops  on 2026-12-18 at 35.0 ships a day
```

Same data, two answers, and the first has a date for which the port has no data at all. The loud failure is easy to
find. Ask the practice database for its status:

```bash
PGDATABASE=course uv run pipeline status
```

```text
Stored data
  none

Jobs
  source   parts  queued  running  succeeded  failed  last_success
  example  1      0       0        0          1       -

Last 10 jobs with an error (full text: jobs.last_error)
  id  source   part  status  attempts  reason
  1   example  PORT  failed  4/4       ValueError: PORT: no rows from 2024-01-01
```

## Questions

1. All jobs succeeded, and the newest price is 12 days old. How can both be true?
2. PortWatch will pause its updates from early 2027. What should monitoring show then?
3. Which single number would you put at the top of a status page?

<details>
<summary>Answers</summary>

1. Nobody has started a job for 12 days. The status of jobs tells you about work that was tried, and the age of the
   data about work that is missing. You need both. (If a job had run, the price connector itself would have refused
   prices that stop more than 7 days ago.)
2. The jobs will fail with "no rows from ...". The dashboard then shows "Paused by the IMF" and not "Failed jobs", in
   [`is_paused`](../../src/pipeline/dashboard/common.py). A warning that is always on teaches people to ignore
   warnings.
3. The number of sources that are older than their limit. It should normally be 0, and it is about what the reader
   needs, not about the machinery.

</details>

Previous: [Answers worth keeping](09-caching.md) | [Course overview](README.md) | Next:
[Ten times the data](11-ten-times.md)
