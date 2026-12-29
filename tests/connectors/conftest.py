import urllib.request
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A connector test that forgets to fake the web fails instead of calling a real site."""

    def refuse(request, timeout=None):
        raise AssertionError(f"test tried to open {request.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr("time.sleep", lambda seconds: None)


@pytest.fixture
def saved():
    """Reads a saved answer. Those marked SYNTHETIC have the real format but made-up numbers.

    The sources of the others allow anyone to pass their data on.
    """
    return lambda name: (Path(__file__).parent / "fixtures" / name).read_bytes()


@pytest.fixture
def answer(monkeypatch):
    """Makes a connector's get() return these bodies in turn. Returns the parameters it was sent."""

    def install(module, *bodies):
        sent, left = [], list(bodies)

        def get(url, params=None, **options):
            sent.append({"url": url, **(params or {}), **options})
            return left.pop(0)

        monkeypatch.setattr(module, "get", get)
        return sent

    return install
