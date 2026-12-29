"""One polite GET, shared by the connectors: pause, timeout, retries, and no secrets in errors."""

import gzip
import http.client
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urlsplit

USER_AGENT = "alt-data-pipeline/0.1"
SOCKET_TIMEOUT = 60  # seconds without a single byte
TOTAL_TIMEOUT = 300  # seconds for one response, so a trickling server cannot hold a worker
ATTEMPTS = 4
LONGEST_WAIT = 300  # a site asking for more than this fails the job, and the queue retries it


def get(url: str, params: dict | None = None, *, pause: float, user_agent: str | None = USER_AGENT) -> bytes:
    """Fetch a URL. `pause` is slept before every request, so one job never exceeds 1/pause per second.

    Retries 429, 5xx and network trouble. Other errors, such as 404, are raised at once.
    """
    request = urllib.request.Request(f"{url}?{urlencode(params)}" if params else url)
    request.add_header("Accept-Encoding", "gzip")
    if user_agent:  # None sends the name of Python's own HTTP library
        request.add_header("User-Agent", user_agent)
    for attempt in range(1, ATTEMPTS + 1):
        time.sleep(pause)
        try:
            return _read(request)
        except (OSError, EOFError, http.client.HTTPException) as error:  # URLError and timeouts are OSErrors
            status = error.code if isinstance(error, urllib.error.HTTPError) else None
            wait = _retry_after(error) if status else None
            if wait is None:
                wait = 5 * 2 ** (attempt - 1)
            final = status is not None and status != 429 and status < 500
            if final or attempt == ATTEMPTS or wait > LONGEST_WAIT:
                # The query string is left out because API keys travel in it.
                parts = urlsplit(url)
                error.add_note(f"{error} (GET {parts.netloc}{parts.path}, attempt {attempt})")
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _read(request: urllib.request.Request) -> bytes:
    deadline = time.monotonic() + TOTAL_TIMEOUT
    chunks = []
    with urllib.request.urlopen(request, timeout=SOCKET_TIMEOUT) as response:
        while chunk := response.read1(1 << 16):
            chunks.append(chunk)
            if time.monotonic() > deadline:
                raise TimeoutError(f"response took longer than {TOTAL_TIMEOUT} s")
        if response.length:  # bytes promised by Content-Length that never came
            raise http.client.IncompleteRead(b"", response.length)
        body = b"".join(chunks)
        return gzip.decompress(body) if response.headers.get("Content-Encoding") == "gzip" else body


def _retry_after(error: urllib.error.HTTPError) -> float | None:
    """The header holds either seconds or a date."""
    value = error.headers.get("Retry-After")
    if not value:
        return None
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError):
        return None
