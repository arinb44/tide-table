# 9. Answers worth keeping

Previous: [Other people's servers](08-other-peoples-servers.md) | [Course overview](README.md) | Next:
[Knowing that it works](10-monitoring.md)

## The problem

The data is stored, and now you want to look at it. The dashboard is built with Streamlit, which runs a page's whole
script again at every click. The page with the lead-lag tests needs 237 tests, each built from years of daily values.
That takes more than a second. Choosing another company in a list should not repeat it, because the answer has not
changed.

## What this code does about it

A *cache* keeps an answer so that the next person who asks the same question gets it without the work. A question that
finds its answer there is a *hit*.

Every page reads the database through one function, [`query`](../../src/pipeline/dashboard/common.py). It carries
`@st.cache_data(ttl=600)`. The question is the name of the analysis function plus its arguments, and the answer is
kept for 600 seconds. This limit is the *time to live*, or TTL.

The price of a cache is that it can be wrong. If a load finishes just after an answer was stored, the page shows the
old numbers for up to ten minutes. Such an answer is *stale*. Is that acceptable? Go back to the requirements of
lesson 1: the sources publish once a day at most, so ten minutes do not matter. For a page that shows a bank balance
they would.

You have used other caches already without noticing. Postgres keeps pages of the table that it has read recently in
memory, 128 MB in this setup. And [`_start`](../../src/pipeline/cli.py) follows the same idea for downloads: do not
ask again for what you already hold.

The code that computes and the code that draws are separate. Everything in `src/pipeline/analysis/` is a plain
function that takes data and returns data. It knows nothing about the cache or the dashboard, so the tests, the report
and a notebook can call the same functions.

## What was rejected

**Clearing the cache whenever new data arrives.** Deciding when a stored answer is no longer valid is called
*invalidation*. It would remove the ten stale minutes. But then every program that writes must know every place that
stores answers, and one forgotten place shows old numbers forever. A TTL repairs itself.

**Saving results in a table** (a *materialised view* is Postgres's version of this). The right step when a question
takes minutes. For one second it adds something that must be refreshed and can be out of date.

**A shared cache server** such as Redis. It is useful when several dashboard programs must share answers. Here there
is one program, and its own memory is closer and simpler.

**No cache.** Also a fair choice at first. Measure before you add one, because each cache is one more place where an
old number can hide.

## Exercise

[cached_page.py](exercises/cached_page.py) asks for all lead-lag tests twice, as the page does. It only reads your
real database. Streamlit prints warnings, because it is running outside a web page. `2>/dev/null` hides them.

```bash
uv run python docs/course/exercises/cached_page.py 2>/dev/null
```

```text
first time: 1.231 s
second time: 0.001 s
```

About a thousand times faster. The other side of the bargain is in [old_answers.py](exercises/old_answers.py), a cache
of ten lines that keeps answers for one second:

```bash
uv run python docs/course/exercises/old_answers.py
```

```text
before the change: 40.0
just after:        40.0
a moment later:    41.0
```

The second line is wrong, and nothing on the page would tell you. Set `KEEP` to 0 and run it again: the second line
becomes 41.0, and every question goes to the database.

## Questions

1. Two people open the page at the same moment and the cache is empty. What happens?
2. Why does the dashboard say "Data up to 20 Dec 2026" under a chart?
3. The report in `docs/reports/` never uses the cache. Why not?

<details>
<summary>Answers</summary>

1. Without protection both would compute the same answer. With thousands of people this is called a cache stampede,
   and it can bring a database down just when the cache expires. The usual cure is to let the first one compute while
   the others wait. Streamlit does this for you: it locks each question, so the second visitor waits for the first
   one's answer.
2. A reader cannot see whether a number is fresh. Showing the date of the data makes staleness visible, whether the
   cause is a cache, a failed job or a slow publisher.
3. It is written once and read many times, so there is nothing to save. And a file that will be kept should not
   contain an answer that was already out of date.

</details>

Previous: [Other people's servers](08-other-peoples-servers.md) | [Course overview](README.md) | Next:
[Knowing that it works](10-monitoring.md)
