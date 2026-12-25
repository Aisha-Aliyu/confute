import os
import re
import subprocess
from contextlib import suppress
from pathlib import Path
from secrets import token_hex
from shutil import copytree
from tempfile import TemporaryDirectory
from threading import Timer
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ValidationError

from confute.dependencies import read_dependencies
from confute.errors import ReadableError

SECONDS = 60
PATIENCE = 30  # seconds on top, for a Docker that hangs
LONGEST_TEST = 100_000
LONGEST_ANSWER = 100_000

_CONTAINER = Path(__file__).parent / "container"
_LOCKED = (
    "--rm",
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
# Docker has no use for any key, so it never gets to see one.
_NOT_FOR_DOCKER = ("ANTHROPIC_", "CLAUDE_", "GITHUB_")

# "missing" means that the test asked for something this version does not have.
type Outcome = Literal["passed", "failed", "missing", "skipped", "crashed", "timed out"]


class SandboxError(ReadableError): ...


class Run(BaseModel, frozen=True):
    """What happened to one test on one version of the code."""

    outcome: Outcome
    error: str = ""
    tests: int = 1


class Sandbox:
    """Runs tests on one version of the code, each in a new container."""

    def __init__(self, code: Path, seconds: int = SECONDS) -> None:
        self._code = code
        self._seconds = seconds
        self._image = _build(code)

    def run(self, test: str) -> Run:
        if "\0" in test or len(test.encode()) > LONGEST_TEST:
            raise SandboxError("A test is plain text of at most 100 KB.")
        name = f"confute-{token_hex(8)}"
        code = f"--mount=type=bind,source={self._code},target=/code,readonly"
        # The limit runs inside, so it holds even if nobody is left to stop the test.
        limited = ("timeout", "--signal=KILL", str(self._seconds))
        witness = ("python", "/confute/witness.py", test)
        _docker(
            "create", f"--name={name}", *_LOCKED, code, self._image, *limited, *witness
        )
        started = monotonic()
        try:
            answer, complaint = self._listen(name)
        finally:
            with suppress(SandboxError):  # most have ended and are gone by now
                _docker("rm", "--force", name)
        with suppress(ValidationError):
            return Run.model_validate_json(answer)
        if monotonic() - started >= self._seconds:
            return Run(outcome="timed out")
        if complaint:
            raise SandboxError(_last_line(complaint.decode(errors="replace")))
        return Run(outcome="crashed")

    def _listen(self, name: str) -> tuple[bytes, bytes]:
        """Start a container. Returns its answer, and any complaint of Docker."""
        command = ["docker", "start", "--attach", name]
        try:
            process = subprocess.Popen(  # noqa: S603  (a list, so no shell reads it)
                command,
                env=_environment(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as error:
            raise SandboxError(f"docker start failed: {error}") from error
        with process:
            limit = Timer(self._seconds + PATIENCE, process.kill)
            limit.start()
            try:
                answer = process.stdout.read(LONGEST_ANSWER) if process.stdout else b""
            finally:
                limit.cancel()
                process.kill()  # or it waits for someone to read the rest
            return answer, process.stderr.read() if process.stderr else b""


def _build(code: Path) -> str:
    """Make an image with pytest and what the project depends on. Returns its id."""
    with TemporaryDirectory(prefix="confute-") as folder:
        context = Path(folder, "context")
        copytree(_CONTAINER, context)
        wanted, limits = read_dependencies(code)
        (context / "requirements.txt").write_text("\n".join(wanted), "utf-8")
        (context / "constraints.txt").write_text("\n".join(limits), "utf-8")
        image = Path(folder, "image")
        _docker(
            *("build", "--load", "--label=confute"),
            *("--progress=plain", f"--iidfile={image}"),
            str(context),
            seconds=600,
        )
        return image.read_text()


def _docker(*arguments: str, seconds: float = 60) -> None:
    command = ["docker", *arguments]
    try:
        done = subprocess.run(  # noqa: S603  (a list, so no shell reads it)
            command,
            env=_environment(),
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


def _environment() -> dict[str, str]:
    return {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(_NOT_FOR_DOCKER)
    }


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
