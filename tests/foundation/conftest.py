import subprocess
import sys
import time
from pathlib import Path

import pytest

from pipeline import connectors, queue

FAKES = str(Path(__file__).parent / "fakes")


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    """Swap the real connectors for the ones in fakes/. Returns their shared log file."""
    monkeypatch.setattr(connectors, "__path__", [FAKES])
    monkeypatch.setattr(queue, "RETRY_SECONDS", 0.05)
    monkeypatch.setenv("PIPELINE_RETRY_SECONDS", "0.05")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("FAKE_SECONDS", "0")
    monkeypatch.delenv("FAKE_API_KEY", raising=False)
    return tmp_path / "log"


@pytest.fixture
def start_worker(fakes):
    """Starts real `pipeline worker` processes and cleans them up."""
    code = (
        "import sys; from pipeline import connectors, cli;"
        "connectors.__path__[:] = sys.argv[1:]; cli.main(['worker'])"
    )
    processes = []

    def start():
        processes.append(subprocess.Popen([sys.executable, "-c", code, *connectors.__path__]))
        return processes[-1]

    yield start
    for process in processes:
        process.kill()
        process.wait()


@pytest.fixture
def wait_for():
    def wait(condition, seconds=30):
        deadline = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < deadline, "timed out"
            time.sleep(0.05)

    return wait
