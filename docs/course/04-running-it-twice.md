# 4. Running it twice

Previous: [Two dates for every value](03-two-dates.md) | [Course overview](README.md) | Next:
[Finding rows fast](05-finding-rows.md)

## The problem

You will run the pipeline again. You will do it because a day has passed, because the network failed, or because you
are not sure the last run worked. Lesson 1 showed what an append does then. A program that must be run exactly once is
a program you are afraid to touch.

An operation is *idempotent* if doing it twice leaves the same result as doing it once. Setting a light switch to "on"
is idempotent. Pressing a toggle is not.

## What this code does about it

[`save`](../../src/pipeline/store.py) can be given the same data any number of times. It has three steps:

1. All rows go into an empty temporary table called `incoming`, with `COPY`, the fastest way to send Postgres many
   rows.
2. `INSERT ... ON CONFLICT DO NOTHING` moves them into `observations`. A row whose primary key is already there is
   skipped. The same run twice adds nothing.
3. A second statement compares each incoming value with the newest one stored, and adds a new version where they
   differ. That statement uses `ON CONFLICT ... DO UPDATE`, which inserts a row or, if it is there already, updates
   it. This is often called an *upsert*.

All of it happens in one *transaction*: a group of changes that take effect together or not at all. If the program
crashes in the middle, Postgres throws the half-finished work away. The half-written file of lesson 1 cannot happen.

`save` returns how many rows it added or changed. On a second run that number is 0, so you can see that nothing
happened.

Loading the whole history each time would be idempotent too, but rude. [`_start`](../../src/pipeline/cli.py) looks up
the last complete load of each part and asks again only from 400 days before it. The overlap is deliberate. Sources
correct recent values, and asking twice costs nothing now.

### A true story: the source that changes every number

Idempotent storage only helps if the source gives the same answer twice. Yahoo's adjusted prices do not.

A *dividend* is money that a company pays to its shareholders. On that day the price falls by about the amount paid,
although nobody lost anything. A *split* replaces one share by several cheaper ones. To make returns comparable, Yahoo
provides an adjusted price, and it adjusts backwards: at every dividend, every earlier price in the history is scaled
down a little.

Stored as they are, each dividend would look like a correction of every earlier day. The store would faithfully keep
thousands of "revisions" that say nothing new, and a price from 2019 would depend on dividends paid in 2026.

So [`parse`](../../src/pipeline/connectors/yahoo.py) computes the adjusted price the other way round. It starts at a
fixed day, [`ANCHOR`](../../src/pipeline/connectors/yahoo.py), and grows forwards. A new dividend then changes only
the days from that dividend on. The returns come out nearly the same, and the past stays still.

## What was rejected

**Delete the range, then insert it again.** Also idempotent, and simpler. But it destroys the old versions that lesson
3 needs, and readers see a hole if the two steps are not in one transaction.

**Asking before each row whether it exists.** One question per row means millions of trips to the database. And
between the question and the insert another worker can add the same row. The primary key decides in one step, without
a gap.

**Remembering which files were processed.** Then the memory and the data can disagree. Here the data is its own
memory.

## Exercise

[run_it_twice.py](exercises/run_it_twice.py) saves 2,000 days of prices several times, then pays a dividend on the
last day in both ways.

```bash
uv run python docs/course/exercises/run_it_twice.py
```

```text
first run:  2000 rows added or changed
second run: 0 rows added or changed
the same prices with invisible noise: 2000 rows added or changed
a dividend, scaled backwards: 1999 rows changed
a dividend, scaled forwards:  1 rows changed
```

A company that pays four times a year would add about 8,000 meaningless rows a year for these 2,000 days.

The third line is a trap of its own. Adding a billionth of a dollar to each price made every row look like a
correction. That is why connectors round their values.

In the line that begins with `forwards =`, change `day == DAYS[-1]` to `day >= DAYS[-100]`, as if the dividend had
been paid 100 days before the end. Run it again: 100 rows change, and 1,900 stay as they were.

## Questions

1. Is "add 1 to the page counter" idempotent? How would you make it so?
2. `save` raises an error if one run contains the same key with two different values. Why not just take the last one?
3. Why does the pipeline ask for 400 days again, and not for one year?

<details>
<summary>Answers</summary>

1. No. Give each visit an id and store the visits with that id as primary key. The counter is then the number of rows,
   and a visit that is sent twice counts once.
2. Two answers for one fact mean that the connector misunderstands the source. Which one is "last" depends on the
   order of the rows, so the stored value would be a matter of luck.
3. Company filings repeat last year's figures for comparison, and sometimes correct them. A report that covers the
   same quarter a year later can come out some weeks after that year is over. The comment beside
   [`OVERLAP`](../../src/pipeline/cli.py) says so.

</details>

Previous: [Two dates for every value](03-two-dates.md) | [Course overview](README.md) | Next:
[Finding rows fast](05-finding-rows.md)
