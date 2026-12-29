"""The README and the course must not go stale: what they cite exists, and the exercises give what they show."""

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline.db import ROOT

COURSE = ROOT / "docs" / "course"
PAGES = [ROOT / "README.md", *sorted(COURSE.glob("*.md"))]
OUR_FOLDERS = r"(?:src|tests|migrations|config|docs)/"
# Words in `code` that belong to Postgres, Python or a shell, or are made up in an exercise.
NOT_OURS = {"EXPLAIN", "VACUUM", "course", "forwards", "KEEP", "p", "r"}
BUILT_IN = re.compile(r"^(docker|uv|git|grep|cp|cd|2>|--)")


def ids(paths):
    return [str(path.relative_to(ROOT)) for path in paths]


@pytest.fixture(scope="module")
def our_words() -> set[str]:
    """Every word in the code, the SQL and the settings."""
    files = [ROOT / name for name in ("compose.yaml", "pyproject.toml", ".env.example")]
    for folder, pattern in (("src", "*.py"), ("tests", "*.py"), ("migrations", "*.sql"), ("config", "*.toml")):
        files += [file for file in (ROOT / folder).rglob(pattern) if file != Path(__file__)]
    return {word for file in files for word in re.findall(r"\w+", file.read_text())}


def defined(file: Path) -> set[str]:
    """The functions, classes and constants of a Python file, or every word of another file."""
    if file.suffix != ".py":
        return set(re.findall(r"\w+", file.read_text()))
    found = set()
    for node in ast.walk(ast.parse(file.read_text())):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found |= {target.id for target in targets if isinstance(target, ast.Name)}
    return found


def problems(page: Path, text: str, our_words: set[str]) -> list[str]:
    found = []
    prose = re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)
    for label, target in re.findall(r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\(([^)\s]+)\)", prose):
        if target.startswith("https://"):
            continue
        file = (page.parent / target.split("#")[0]).resolve()
        if not file.exists():
            found.append(f"no file {target}")
        elif symbol := re.fullmatch(r"`([\w.]+)`", label):
            if file.is_file() and symbol[1].split(".")[-1] not in defined(file):
                found.append(f"{symbol[1]} is not defined in {target}")
    for path in re.findall(rf"(?<![\w/.]){OUR_FOLDERS}[\w./-]*\w", re.sub(r"\]\([^)]*\)", "", text)):
        if not (ROOT / path).exists():
            found.append(f"no file {path}")
    for code in re.findall(r"`([^`\n]+)`", prose):
        name = re.fullmatch(r"@?([A-Za-z_][\w.]*)(\(.*\))?", code)  # a name, a.dotted.name or a call()
        if name and not BUILT_IN.match(code) and not re.search(r"\.(py|sql|toml|md)$", name[1]):
            found += [f"nothing is called {word} (in `{code}`)" for word in name[1].split(".") if word not in our_words | NOT_OURS]
        elif re.fullmatch(r"[\w./-]+\.(py|sql|toml|md)", code) and not list(ROOT.glob(f"**/{Path(code).name}")):
            found.append(f"no file {code}")
    return found


@pytest.mark.parametrize("page", PAGES, ids=ids(PAGES))
def test_every_file_and_name_cited_exists(page, our_words):
    assert problems(page, page.read_text(), our_words) == []


@pytest.mark.parametrize("text", [
    "[x](src/pipeline/gone.py)", "`src/pipeline/gone.py`", "[`gone`](src/pipeline/queue.py)", "`queue.not_there`", "`not_there()`",
    "[`Job.gone`](src/pipeline/queue.py)", "`gone_file.sql`", "```bash\nuv run python docs/course/exercises/gone.py\n```",
])
def test_the_check_notices_what_is_missing(text, our_words):
    assert problems(ROOT / "README.md", text, our_words)


def test_every_lesson_has_its_parts_and_is_in_the_overview():
    overview = (COURSE / "README.md").read_text()
    lessons = sorted(COURSE.glob("[0-9]*.md"))
    assert len(lessons) == 12
    for lesson in lessons:
        text = lesson.read_text()
        assert f"]({lesson.name})" in overview
        for part in ("## The problem", "## What this code does about it", "## What was rejected", "## Exercise", "## Questions", "<summary>Answers</summary>", "```bash", "```text"):
            assert part in text, f"{lesson.name}: {part}"


SCRIPTS = [file for file in sorted((COURSE / "exercises").glob("*.py")) if file.stem not in ("scratch", "how_big", "cached_page")]  # those read real data


@pytest.mark.parametrize("script", SCRIPTS, ids=ids(SCRIPTS))
def test_an_exercise_prints_what_its_lesson_shows(script, test_database):
    """Numbers are left out, because times and races differ. The words must be the same."""
    command = f"uv run python {script.relative_to(ROOT)}"
    shown = [
        block for lesson in COURSE.glob("[0-9]*.md")
        for block in re.findall(rf"^```bash\n{re.escape(command)}\n```\n\n```text\n(.*?)^```", lesson.read_text(), flags=re.S | re.M)
    ]
    assert len(shown) == 1
    environment = os.environ | {"COURSE_DATABASE": f"{os.environ['PGDATABASE']}_course"}
    try:
        ran = subprocess.run([sys.executable, script], env=environment, capture_output=True, text=True, timeout=120)
    finally:
        subprocess.run([sys.executable, script.with_name("scratch.py")], env=environment, check=True, capture_output=True)
    assert ran.returncode == 0, ran.stderr

    def words(text: str) -> str:
        return re.sub(r"[\d.,]*\d", "#", text)

    assert words(ran.stdout) == words(shown[0])
