import os

REQUIRED_ENV = ("FAKE_API_KEY",)


def fetch(start, end):
    raise ValueError(f"bad url https://example.com/?key={os.environ['FAKE_API_KEY']}")
