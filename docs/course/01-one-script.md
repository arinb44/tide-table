# 1. One script, one file

[Course overview](README.md) | Next: [From files to one table](02-one-table.md)

## The problem

You have an idea. Ships carry goods weeks before the goods are sold. If fewer ships arrive at Los Angeles, perhaps a retailer's share price falls a few weeks later. To check this you need ship counts, share prices, and a program that compares them. Data like ship counts, which does not come from the companies' own accounts, is called *alternative data*.

The simplest program that could work is one script. It downloads prices for one *ticker* (the short code of a share,
such as WMT for Walmart) and appends them to a file. One user, one file, no server. That is a good first version, and
for a question you ask once it may be the last version too.

Then you run it a second time.

## What this code does about it

Before adding anything, write down what the system must do. These are its *requirements*. The useful ones have
numbers, or can be checked. For this project they are:

| Question | Answer | What it decides |
|---|---|---|
| Who uses it? | One person, on one computer | No accounts, and no cluster (many computers working as one) |
| How fresh must data be? | A day. The sources publish daily, weekly or quarterly | A run started by hand is enough |
| How long may a page take? | A few seconds | A plain database can answer |
| What must never happen? | A test that uses data nobody had yet, or a number that is wrong without saying so | Lessons 3, 4 and 10 |
| What may happen? | A source is down for a day | Try again later, keep the rest |
| What are we allowed to do? | Ask slowly, and give our own name | Lesson 8 |
| How much data? | See below | Everything in lessons 11 and 12 |

The last row is an *estimate*, and it is worth making before you choose any technology. Multiply three things: how many places, how many numbers for each place each day, and how many days. IMF PortWatch counts ships at 28 straits and canals, with 14 numbers each, since 1 January 2019. This project also follows 40 ports with 21 numbers each. You can
check those counts in the code: [`METRICS`](../../src/pipeline/connectors/portwatch.py) for the straits, [`METRICS`](../../src/pipeline/connectors/portwatch_ports.py) for the ports.

That comes to about 3.6 million numbers. A spreadsheet stops at about one million rows. One ordinary database on a laptop does not notice 3.6 million. So the estimate rules out one tool and tells you that you do not need the heavy ones.

The script itself survives in the finished system. Each source is still one small module with a function that downloads and yields rows, for example [`fetch`](../../src/pipeline/connectors/wikipedia.py). Everything in the next
nine lessons is there because of what goes wrong around that function.

## What was rejected

**Files, one per source.** Files are easy to read and need no server. But a file cannot refuse a duplicate, cannot undo half a write, and cannot let two programs write safely at once. You would have to write all of that yourself.

**Starting with the big design.** Streaming systems and clusters solve problems of scale. The estimate says this project has none. Its hard problems are correctness and other people's servers.

## Exercise

Run the first version twice, then crash it halfway. The script [one_script.py](exercises/one_script.py) reads an
answer in Yahoo's format, with made-up prices, and writes to a temporary folder.

```bash
uv run python docs/course/exercises/one_script.py
```

```text
after the first run : 23 lines, 23 different days
after the second run: 46 lines, 23 different days
after a crash       : 9 lines, 9 different days
```

The second run doubled every row. After the crash the file looks perfectly healthy, and nothing in it says that 14
days are missing.

Now check the estimate. The straits have 2,911 days so far and the ports 2,909, because ports are published a little
later.

```bash
uv run python -c "print(28 * 14 * 2911, 40 * 21 * 2909)"
```

```text
1141112 2443560
```

```bash
uv run pipeline status
```

```text
Stored data
  source           series  observations  latest_observed  latest_available
  census           1       31            2026-09-30       2026-11-24
  portwatch        392     1141112       2026-12-20       2026-12-29
  portwatch_ports  840     2443560       2026-12-18       2026-12-29
  sec_edgar        108     3354          2026-11-22       2026-12-16
  wikipedia        19      55134         2026-12-26       2026-12-28
  yahoo            42      82728         2026-12-24       2026-12-24
```

Three multiplications gave the exact size of the two largest sources. (The command also prints jobs, which are the subject of lesson 6. Your numbers will be larger if you loaded later.)

## Questions

1. Which requirement in the table would change most of the design if its answer were different?
2. Ports have 21 numbers a day and 40 are followed. What would following 2,000 ports do to the row count?
3. Why is the crash worse than the duplicate rows?

<details>
<summary>Answers</summary>

1. "How fresh must data be?" is a strong candidate. If the answer were "within a second", a run started by hand, jobs
   that take minutes and answers kept for ten minutes would all be wrong. "Who uses it?" is another good answer.
2. 2,000 × 21 × 2,909 is about 122 million rows, 50 times the ports' rows today. Lesson 12 shows that the downloading
   would become a problem before the storing.
3. Duplicates can be seen and removed. Missing days look the same as a complete file, so you would draw conclusions
   from them.

</details>

[Course overview](README.md) | Next: [From files to one table](02-one-table.md)
