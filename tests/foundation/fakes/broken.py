from pipeline.connectors import Observation


def fetch(start, end):
    yield Observation("units", "AAA", start, end, 1.0)
    raise ValueError("source exploded")
