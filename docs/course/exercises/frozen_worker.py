"""Lesson 7. A worker freezes with old data in its hands, and wakes up after another has finished."""

from datetime import date

from pipeline import queue, store
from pipeline.connectors import Observation

from scratch import fresh

DAY = date(2024, 3, 1)


def value(number: float) -> list[Observation]:
    return [Observation("ships", "Suez Canal", DAY, DAY, number)]


def a_freezes_and_b_finishes(conn) -> queue.Job:
    """Worker A claims the job and freezes. Its lease runs out, so worker B gets the job and saves 105."""
    conn.execute("TRUNCATE jobs, observations, series")
    queue.enqueue(conn, "example", DAY, DAY)
    queue.LEASE_SECONDS, queue.RETRY_SECONDS = -1, 0  # A's lease is over at once
    a = queue.claim(conn, "A")
    queue.LEASE_SECONDS = 60
    b = queue.claim(conn, "B")
    with conn.transaction():
        queue.complete(conn, b, store.save(conn, "example", value(105)))
    return a


def newest(conn) -> float:
    return conn.execute("SELECT value FROM observations_as_of('example', 'ships')").fetchone()[0]


with fresh() as conn:
    a = a_freezes_and_b_finishes(conn)
    print("B saved:", newest(conn))
    store.save(conn, "example", value(100))  # A wakes up and saves first, then would report
    print("rejected design, after A woke up:", newest(conn))

    a = a_freezes_and_b_finishes(conn)
    try:
        with conn.transaction():  # as in worker.run_next: the data and the end of the job together
            rows = store.save(conn, "example", value(100))
            queue.complete(conn, a, rows)
    except queue.LeaseLost as error:
        print("this design, A is refused:", error)
    print("this design, after A woke up:", newest(conn))
