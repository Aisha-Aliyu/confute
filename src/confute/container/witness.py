"""Runs inside the container: takes one test and answers with one line of JSON."""

import json
import os
import re
import sys
import tomllib
import traceback
from contextlib import suppress
from types import ModuleType
from typing import Any

import pytest

SCRATCH = "/tmp"  # noqa: S108  (nobody else is in the container)
TEST = f"{SCRATCH}/test_proof.py"
PATHS = ["/code/src", "/code", SCRATCH]
LONGEST = 2_000
WRONG_CALL = re.compile(r"\(\) (takes|missing|got an unexpected|got multiple|got some)")


class Witness:
    """Watches pytest and remembers what happened to the test."""

    def __init__(self) -> None:
        self.tests = 0
        self.outcome = "crashed"
        self.error = ""

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self.tests = len(session.items)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.skipped:
            self.outcome = "skipped"
        elif report.passed and report.when == "call":
            self.outcome = "passed"

    def pytest_exception_interact(self, call: pytest.CallInfo[Any]) -> None:
        if self.error or not call.excinfo:
            return
        error = call.excinfo.value
        if isinstance(error, pytest.Collector.CollectError):
            error = error.__cause__ or error
        self.outcome = "missing" if _is_missing(error) else "failed"
        self.error = "".join(traceback.format_exception_only(error)).strip()


def _is_missing(error: BaseException) -> bool:
    """Whether the test asked for something that this version does not have."""
    step = error.__traceback__
    while step and step.tb_next:
        step = step.tb_next
    if not step or step.tb_frame.f_code.co_filename != TEST:
        return False  # it happened inside the code, so the code was there
    match error:
        case ImportError():
            return True
        case AttributeError():
            return _is_from_the_project(error.obj)
        case TypeError():
            return bool(WRONG_CALL.search(str(error)))
    return False


def _is_from_the_project(thing: object) -> bool:
    if not isinstance(thing, ModuleType):
        kind = thing if isinstance(thing, type) else type(thing)
        thing = sys.modules.get(kind.__module__)
    return str(getattr(thing, "__file__", None)).startswith("/code/")


def _leave_a_name() -> None:
    """Write down the name and version of the project, as installing it would.

    A lot of code looks up its own version, and stops when it finds none.
    """
    with open("/code/pyproject.toml", "rb") as file:
        project = tomllib.load(file)["project"]
    name, version = project["name"], project.get("version", "0")
    folder = f"{SCRATCH}/{re.sub(r'[^\w.]', '_', name)}-0.dist-info"
    os.mkdir(folder)
    with open(f"{folder}/METADATA", "w", encoding="utf-8") as file:
        file.write(f"Name: {name}\nVersion: {version}\n")


def main() -> None:
    with open(TEST, "w", encoding="utf-8") as file:
        file.write(sys.argv[1])
    # From here on, whatever the code prints goes nowhere.
    answer = os.fdopen(os.dup(1), "w")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    # Only now, so that a json.py in the project can't replace the one above.
    sys.path[:1] = PATHS
    os.environ["PYTHONPATH"] = ":".join(PATHS)
    with suppress(Exception):  # plenty of projects have no such file
        _leave_a_name()

    witness = Witness()
    pytest.main(["-vv", "-p", "no:cacheprovider", TEST], plugins=[witness])
    json.dump(vars(witness) | {"error": witness.error[:LONGEST]}, answer)
    answer.flush()
    os._exit(0)  # without waiting for threads that the code left running


if __name__ == "__main__":
    main()
