import gzip
import http.client
import io
import time
import urllib.error
import urllib.request
from email.message import Message

import pytest

from pipeline.connectors._http import get


class Response(io.BytesIO):
    def __init__(self, body=b"ok", missing=0, encoding=None):
        super().__init__(body)
        self.length = missing
        self.headers = {"Content-Encoding": encoding}


def refusal(code, retry_after=None):
    headers = Message()
    if retry_after:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://example.com/x?key=SECRET", code, "no", headers, None)


@pytest.fixture
def server(monkeypatch):
    """Plays back answers. Returns the requests received and the seconds slept."""

    def play(*answers):
        left, requests, sleeps = list(answers), [], []

        def urlopen(request, timeout):
            assert timeout
            requests.append(request)
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(time, "sleep", sleeps.append)
        return requests, sleeps

    return play


def test_waits_as_long_as_the_site_asks_then_tries_again(server):
    requests, sleeps = server(refusal(429, "42"), refusal(503), Response())
    assert get("https://example.com/x", pause=1) == b"ok"
    assert len(requests) == 3
    assert sleeps == [1, 42, 1, 10, 1]


def test_retry_after_may_be_a_date(server):
    _, sleeps = server(refusal(429, "Wed, 21 Oct 2015 07:28:00 GMT"), Response())
    assert get("https://example.com/x", pause=1) == b"ok"
    assert sleeps == [1, 0, 1]


@pytest.mark.parametrize("error, tries", [(refusal(404), 1), (refusal(500), 4), (TimeoutError("slow"), 4), (refusal(429, "9999"), 1)])
def test_gives_up_without_showing_the_query(server, error, tries):
    requests, _ = server(*[error] * 4)
    with pytest.raises(type(error)) as caught:
        get("https://example.com/x", {"key": "SECRET"}, pause=0)
    assert len(requests) == tries
    assert "example.com/x" in caught.value.__notes__[-1]
    assert "SECRET" not in caught.value.__notes__[-1]


def test_a_cut_off_answer_is_an_error(server):
    server(*[Response(b"half", missing=10) for _ in range(4)])
    with pytest.raises(http.client.IncompleteRead):
        get("https://example.com/x", pause=0)


def test_unpacks_gzip(server):
    server(Response(gzip.compress(b"hello"), encoding="gzip"))
    assert get("https://example.com/x", pause=0) == b"hello"
