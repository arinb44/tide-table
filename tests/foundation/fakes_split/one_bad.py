from pipeline.connectors import Observation


def parts():
    return ["AAA", "BAD", "CCC", "AAA"]  # the repeat must not become a second job


def fetch(start, end, part):
    yield Observation("units", part, start, end, 1.0)
    if part == "BAD":
        raise ValueError("no such ticker")
