import os


def record(line: str) -> None:
    """Append one line to the file the test reads. O_APPEND keeps parallel writers apart."""
    with open(os.environ["FAKE_LOG"], "a") as file:
        file.write(line + "\n")
