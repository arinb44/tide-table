# 3. Two dates for every value

Previous: [From files to one table](02-one-table.md) | [Course overview](README.md) | Next:
[Running it twice](04-running-it-twice.md)

## The problem

To find out whether ships lead share prices, you replay the past: stand on 5 March 2024, look at the data, and see
what the share did next. This is a *backtest*. It is only fair if you look at what people could see on that day. If
the test uses a number that was published later, it cheats. That mistake is called *look-ahead*, and it makes useless
ideas look brilliant.

A table with one date per value cannot prevent it. On 1 March 40 ships passed the Suez Canal. That count was published
on 10 March, and corrected to 55 in June. Which number belongs to 1 March? For a chart, 55. For someone standing on 1
April, 40. For someone standing on 5 March, neither.

## What this code does about it

Every value has two dates. `observed_date` is the day it describes. `available_date` is the first day the public could
know it. A correction does not overwrite anything. It is a new row with the same `observed_date` and a later
`available_date`. A database that can answer "what did we know on that day?" is called *point in time*.

The SQL function `observations_as_of` in [001_observations.sql](../../migrations/001_observations.sql) answers that
question: for each day it returns the newest version that was public by the date you give. The tests go through time
in the same way, one trading day after another, in [`known_change`](../../src/pipeline/analysis/signals.py). A test in
[test_lead_lag.py](../../tests/analysis/test_lead_lag.py) plants wild corrections on one day and checks that no
earlier result moves.

Sometimes the source corrects a number without saying so. [`save`](../../src/pipeline/store.py) notices that the new
value differs from the newest one stored, keeps the old row, and records the new value as available from today.

### A true story: history that nobody could have downloaded

PortWatch counts go back to 1 January 2019. The IMF publishes each week's counts a few days later, so the first
version of the connector dated every value "the day plus 9". That looked careful, and it was wrong. PortWatch opened
on 15 November 2023. A backtest standing in 2021 would have traded on ship counts from a website that did not exist.

The fix is one function, [`_public_since`](../../src/pipeline/connectors/portwatch.py): a value counts as public after
the lag, but never before its series was first published. It made the strict tests, which use only what was public on each date, much shorter. They start in
November 2023, or at the end of 2024 for container ships. The longer history can still be explored, but the results
are then labelled as exploratory, and never count as evidence.

## What was rejected

**Overwriting the old value.** This is what most programs do, and it is right for a shopping cart. Here it would
destroy the evidence of what was known.

**A copy of the whole database every day.** It answers the same question, but 365 copies of 327 MB are about 119 GB a
year, nearly all of it unchanged. A second date stores only what changed.

**Using the day we downloaded a value** as the date it became known. It is honest, and for data loaded from now on it
would be nearly right. But it would date all of 2019 to 2026 on the day of your first run, and leave nothing to test.

One limit remains, and the [report](../reports/) repeats it: a correction made before our first download is invisible.
The first value we see is taken as the original.

## Exercise

[two_dates.py](exercises/two_dates.py) stores the example above and stands on three different days.

```bash
uv run python docs/course/exercises/two_dates.py
```

```text
on 2024-03-05 the ships of 2024-03-01 were known as: nothing yet
on 2024-04-01 the ships of 2024-03-01 were known as: 40.0
on 2024-07-01 the ships of 2024-03-01 were known as: 55.0
ships of 2021-06-01: with the lag alone 2021-06-10, really public 2023-11-15
ships of 2024-06-01: with the lag alone 2024-06-10, really public 2024-06-10
```

The fourth line is the story above: more than two years of look-ahead in one missing rule.

Company filings are full of real versions. This lists what Mattel (`MAT`) reported at different times as its profit
for the first quarter of 2021. It was a loss, so the numbers are negative:

```bash
docker compose exec postgres psql -U pipeline -d pipeline -c "SELECT observed_date, available_date, value / 1e6 AS millions FROM observation_versions WHERE source = 'sec_edgar' AND metric = 'net_income_quarter_usd' AND entity = 'MAT' AND observed_date = '2021-03-31' ORDER BY available_date"
```

```text
 observed_date | available_date | millions 
---------------+----------------+----------
 2021-03-31    | 2021-04-29     | -115.218
 2021-03-31    | 2021-08-09     | -112.385
 2021-03-31    | 2021-11-04     | -112.385
 2021-03-31    | 2022-05-03     | -112.385
 2021-03-31    | 2022-08-09     | -112.385
 2021-03-31    | 2022-11-01     | -112.385
(6 rows)
```

The first filing said 115.2 million, and from August 2021 on it was 112.4 million. Someone standing on 1 June 2021 saw
only the first number. Later filings repeat the figure, so it has a row for each of them.

## Questions

1. A source publishes yesterday's value every morning, but sometimes a day late. Should you date it one or two days
   after?
2. Why must a connector never set `available_date` to today's date?
3. Share prices have the same date twice. Is that look-ahead?

<details>
<summary>Answers</summary>

1. Two. A date that is too late makes the test a little pessimistic. A date that is too early makes it cheat, and
   nothing warns you.
2. Every run would produce a different key for the same fact, so each run would add another version of the whole
   history. The next lesson is about this.
3. The closing price is public the same evening, so the date is right. But you cannot trade at a price that you learn
   when the market has closed. So [`forward_returns`](../../src/pipeline/analysis/returns.py) starts counting at the
   close of the next trading day.

</details>

Previous: [From files to one table](02-one-table.md) | [Course overview](README.md) | Next:
[Running it twice](04-running-it-twice.md)
