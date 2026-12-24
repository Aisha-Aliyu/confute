import os
import re
import subprocess
import tomllib
from contextlib import suppress
from pathlib import Path
from secrets import token_hex
from shutil import copytree
from tempfile import TemporaryDirectory
from threading import Timer
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

SECONDS = 60
LONGEST_TEST = 100_000
LONGEST_ANSWER = 100_000
LONGEST_LIST = 1_000_000

_CONTAINER = Path(__file__).parent / "container"
_LOCKED = (
    "--network=none",
    "--read-only",
    "--tmpfs=/tmp:size=64m",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--user=65534:65534",  # nobody
    "--memory=1g",
    "--memory-swap=1g",  # the total, so no swap on top of the memory
    "--pids-limit=256",
    "--log-driver=none",  # Docker would otherwise save everything it prints
)


class SandboxError(Exception):
    """Something the person running the command can read and act on."""


class Run(BaseModel):
    """What happened to one test on one version of the code."""

    model_config = ConfigDict(frozen=True)

    outcome: Literal["passed", "failed", "unable", "skipped", "crashed", "timed out"]
    error: str = ""
    tests: int = 1


class Sandbox:
    """Runs tests on one version of the code, each in a new container."""

    def __init__(self, code: Path, seconds: float = SECONDS) -> None:
        self._code = code
        self._seconds = seconds
        self._image = _build(code)

    def run(self, test: str) -> Run:
        if "\0" in test or len(test.encode()) > LONGEST_TEST:
            raise SandboxError("A test is plain text of at most 100 KB.")
        name = f"confute-{token_hex(8)}"
        code = f"--mount=type=bind,source={self._code},target=/code,readonly"
        _docker("create", f"--name={name}", *_LOCKED, code, self._image, test)
        started = monotonic()
        command = ["docker", "start", "--attach", name]
        with subprocess.Popen(  # noqa: S603  (a list, so no shell reads it)
            command,
            env=_without_token(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process:
            limit = Timer(self._seconds, process.kill)
            limit.start()
            try:
                answer = process.stdout.read(LONGEST_ANSWER) if process.stdout else b""
            finally:
                late = monotonic() - started >= self._seconds
                limit.cancel()
                # This only stops the docker command. The container has to go too.
                process.kill()
                _docker("rm", "--force", name)
            complaint = process.stderr.read() if process.stderr else b""
        with suppress(ValidationError):
            return Run.model_validate_json(answer)
        if late:
            return Run(outcome="timed out")
        if complaint:
            raise SandboxError(_last_line(complaint.decode(errors="replace")))
        return Run(outcome="crashed")


def _build(code: Path) -> str:
    """Make an image with pytest and what the project depends on. Returns its id."""
    with TemporaryDirectory(prefix="confute-") as folder:
        context = Path(folder, "context")
        copytree(_CONTAINER, context)
        _copy_lists(code, context / "lists")
        image = Path(folder, "image")
        _docker(
            *("build", "--load", "--progress=plain", f"--iidfile={image}"),
            str(context),
            seconds=600,
        )
        return image.read_text()


def _copy_lists(code: Path, target: Path) -> None:
    """Copy what the project says it depends on, and none of its code."""
    target.mkdir()
    requirements = target / "requirements.txt"
    requirements.touch()
    dependencies = _dependencies(code / "pyproject.toml")
    if dependencies is not None:
        requirements.write_text("\n".join(dependencies), "utf-8")
        return
    # requirements.txt often points at the others.
    for pattern in ("requirements*.txt", "requirements/*.txt", "constraints*.txt"):
        for file in filter(Path.is_file, code.glob(pattern)):
            copy = target / file.relative_to(code)
            copy.parent.mkdir(exist_ok=True)
            copy.write_bytes(file.read_bytes())


def _dependencies(pyproject: Path) -> list[str] | None:
    try:
        with pyproject.open("rb") as file:
            settings = tomllib.loads(file.read(LONGEST_LIST).decode())
        return [str(name) for name in settings["project"]["dependencies"]]
    except OSError, ValueError, KeyError, TypeError, RecursionError:
        return None


def _docker(*arguments: str, seconds: float = 60) -> None:
    command = ["docker", *arguments]
    try:
        done = subprocess.run(  # noqa: S603  (a list, so no shell reads it)
            command,
            env=_without_token(),
            capture_output=True,
            errors="replace",
            timeout=seconds,
        )
    except FileNotFoundError as error:
        raise SandboxError(
            "Confute runs tests in Docker, and it is not installed."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise SandboxError(f"docker {arguments[0]} took too long.") from error
    if done.returncode != 0:
        raise SandboxError(f"docker {arguments[0]} failed: {_explain(done.stderr)}")


def _without_token() -> dict[str, str]:
    """Docker has no use for the token, so it never gets to see it."""
    return {name: text for name, text in os.environ.items() if name != "GITHUB_TOKEN"}


def _explain(log: str) -> str:
    """Find the reason in what Docker printed."""
    step = re.search(r"^#(\d+) ERROR", log, re.MULTILINE)
    if step:
        # A line of a build looks like "#8 0.271 error: No solution found".
        said = re.findall(rf"^#{step[1]} [\d.]+ (.+)$", log, re.MULTILINE)
        if said:
            return " ".join(line.strip() for line in said)
    return _last_line(log)


def _last_line(text: str) -> str:
    return " ".join(text.strip().splitlines()[-1:])
