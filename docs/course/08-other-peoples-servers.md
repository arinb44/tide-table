# 8. Other people's servers

Previous: [When a worker dies, or only seems to](07-failures.md) | [Course overview](README.md) | Next:
[Answers worth keeping](09-caching.md)

## The problem

With a queue you can start 50 workers. All of them would then ask the same public website for data in the same second.
At best the website refuses you. At worst you slow it down for everyone else.

Your system now depends on something you do not control. The limits of the design are set by other people's rules, and
the rules are not always written where you look.

## What this code does about it

There are two different limits, and you need both.

**How many at once.** Each connector may set [`MAX_PARALLEL`](../../src/pipeline/connectors/portwatch_ports.py), the
number of its jobs that may run at the same time, counted over all workers. The default is 2. `claim` skips a source
that is at its limit and gives the worker something else to do.

**How often.** [`get`](../../src/pipeline/connectors/_http.py) sleeps before every request. A maximum number of
requests in a period is a *rate limit*. Wikimedia allows 10 a minute to clients that give no contact address, so its
connector uses one job at a time and a [`PAUSE`](../../src/pipeline/connectors/wikipedia.py) of 7 seconds. `get` also
obeys a server that says "try again in 60 seconds".

### A true story: two workers and one last slot

The first idea for the limit was simple: count the running jobs of the source, and take one more if there is room. Now
let two workers do that at the same moment. One slot is left. Both count, both see one free slot, and both take it.
When the result depends on who is a moment faster, it is a *race condition*.

`SKIP LOCKED` does not help here. The two workers take different jobs, so they never meet at the same row. What they
share is the count.

So [`claim`](../../src/pipeline/queue.py) lets only one worker choose at a time. It takes an *advisory lock*, a lock
on a name you make up, here "pipeline claim". It must be a statement of its own. In Postgres a statement sees the data
as it was when the statement began. If the lock and the count were one statement, the second worker would wait for the
lock and then count with the old picture.

### A true story: slow, and still over the limit

PortWatch's server allows 6,000 a minute. The first full load of the ports sent about 6 requests a minute, one at a
time. It was refused anyway:

    API calls quota exceeded (6010 request units)! maximum allowed request units (6000) per Minute.

The server counts work, not requests. The whole history of one port, 2,909 days with 21 numbers, cost roughly 1,300
units. A limit on the total you may use is a *quota*, and you have to know its unit. Now the pause for ports is 15
seconds, so 4 histories a minute, or about 5,200 units.

The queue took care of the five refused jobs. Each failed once, waited, and succeeded on the second attempt.

### A true story: a refusal that looked like success

In the final check of this project, a refresh failed for 23 of 68 ports and straits. The quota was already used up before our first
request, perhaps by other people. The server did say what to do: "Retry after 60 sec". But it said so inside an answer
with HTTP status 200, which means "all is well". The code that waits on a status of 429, "too many requests", never saw
one. The queue tried again after 15, 30 and 60 seconds, which was too soon, and gave up.

Now [`download`](../../src/pipeline/connectors/portwatch.py) reads the message and waits as long as it is asked to. If
the server refuses for 15 minutes, `download` stops asking and lets the remaining jobs fail at once. That is a *circuit
breaker*: like the one in your home, it cuts the connection when something is wrong, so that 68 jobs do not each keep
knocking on a busy door.

### A true story: the source that would not answer our name

Every request carries the name of the program that sends it. This one says what it is:
[`USER_AGENT`](../../src/pipeline/connectors/_http.py). The first source for online retail sales was FRED, a public
database of the Federal Reserve Bank of St. Louis. Requests under the pipeline's own name were never answered.
Requests under the default name of Python's library were, and for a while the connector used that.

It worked, and it was the wrong fix. If a server does not want a client like yours, pretending to be another client is
a disguise. FRED only repeats these figures from the US Census Bureau, which publishes them in a spreadsheet and
answers our name. So [census.py](../../src/pipeline/connectors/census.py) replaced it.

The original publisher is often the better source for other reasons too. There is one party less that can be late,
stop, or change the data.

## What was rejected

**A counter of free slots.** A worker would subtract one at the start and add one at the end. If it dies in between,
the slot is lost for good. Counting the running jobs cannot go wrong like that, because lesson 7 already cleans up
after dead workers.

**One lock for each source.** It would let workers claim for different sources at the same moment. But a claim takes
about a millisecond, and jobs take seconds. A comment in `claim` says when to change this.

**Working around limits** with several addresses or invented names. It breaks the source's rules, and it ends with
being blocked.

## Exercise

[last_slot.py](exercises/last_slot.py) sends 8 workers after one last slot, 20 times, without the lock and with it.

```bash
uv run python docs/course/exercises/last_slot.py
```

```text
without_lock: limit broken, most jobs running at once 6
with_lock: limit kept, most jobs running at once 2
```

The first number changes from run to run. The second does not.

Now do the arithmetic of the second story. How many units a minute do different pauses cost, at 1,300 a history?

```bash
uv run python -c "print([(pause, 60 // pause * 1300) for pause in (5, 10, 15, 20)])"
```

```text
[(5, 15600), (10, 7800), (15, 5200), (20, 3900)]
```

15 seconds is the shortest of these that stays under 6,000.

## Questions

1. `MAX_PARALLEL` for ports is 1, and there is a pause of 15 seconds. Would `MAX_PARALLEL = 2` with a pause of 30
   seconds be the same for the server?
2. A new ticker is added and `ingest` asks again only for recent days. Why does that also protect the server's quota?
3. PortWatch has over 2,000 ports. Why does [`MOST_PORTS`](../../src/pipeline/config.py) stop at 45?

<details>
<summary>Answers</summary>

1. On average yes, but two jobs can send their requests at the same moment. With a quota per minute that is fine. With
   a limit on simultaneous connections it is not.
2. The quota counts work. A request for 400 days costs much less than one for eight years, and only the new ticker
   needs its whole history.
3. The IMF asks for permission before automated bulk downloads. A technical limit tells you what you *can* do, and the
   terms tell you what you *may* do. The second one is a requirement too.

</details>

Previous: [When a worker dies, or only seems to](07-failures.md) | [Course overview](README.md) | Next:
[Answers worth keeping](09-caching.md)
