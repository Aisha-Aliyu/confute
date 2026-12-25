from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from confute.checkout import Checkout
from confute.proof import Proof, Verdict
from confute.sandbox import Run

LONGEST_FILE = 1_000_000  # bytes
MOST_LINES = 400
MOST_MATCHES = 50
WIDEST = 300


class ToolError(Exception):
    """Something the agent can read and correct."""


# The model gets the text of these three classes as its instructions for each tool.


class Read(BaseModel, frozen=True):
    """Show part of a file, with line numbers. At most 400 lines at a time."""

    path: str = Field(description="From the top of the repository, like src/shop.py")
    first_line: int = Field(default=1, ge=1)
    last_line: int | None = Field(default=None, ge=1)
    version: Literal["new", "old"] = "new"


class Search(BaseModel, frozen=True):
    """Find the lines of the repository that contain some text, exactly as written."""

    text: str = Field(min_length=2)
    version: Literal["new", "old"] = "new"


# The limits keep a finding small enough for one comment on GitHub.
class Claim(BaseModel, frozen=True):
    """Prove a bug. Runs your test on the code before and after the change.

    The answer is proven, already broken, refuted or inconclusive. Only what is proven
    reaches the author.
    """

    claim: Annotated[str, AfterValidator(lambda text: " ".join(text.split()))] = Field(
        description="What goes wrong and when, in one or two plain sentences.",
        pattern=r"\S",
        max_length=600,
    )
    path: str = Field(description="The file in the new code that has the bug")
    line: int = Field(description="The line of the bug in that file", ge=1)
    rule_path: str = Field(
        description="The file in the new code that says what should happen."
        " A docstring, a comment, documentation, a type or an existing test"
    )
    rule_line: int = Field(description="The line in that file that says it", ge=1)
    test: str = Field(
        description="A Python file with one pytest function",
        pattern=r"^[^\x00]+$",  # the null character can't be handed to a program
        max_length=6_000,
    )
    prediction: str = Field(
        description="Part of the error that the test shows on the new code,"
        ' like "assert 90 == 100" or "KeyError: \'price\'"',
        max_length=500,
    )


@dataclass(frozen=True, slots=True)
class Finding:
    claim: Claim
    rule: str  # what the line that says what should happen says
    proof: Proof


class Tools:
    """What the agent can do. The answers are text for the model to read."""

    def __init__(
        self,
        code: Checkout,
        prove: Callable[[str, str], Proof],
        tell: Callable[[str], None],
    ) -> None:
        self._folders = {"new": code.after.resolve(), "old": code.before.resolve()}
        self._prove = prove
        self.tell = tell
        self.findings: list[Finding] = []
        self.verdicts: list[Verdict] = []

    def read_code(self, wanted: Read) -> str:
        lines = self._lines(wanted.path, wanted.version)
        first = wanted.first_line
        last = min(wanted.last_line or len(lines), len(lines), first + MOST_LINES - 1)
        shown = [
            f"{number:>5}  {_cut(lines[number - 1])}"
            for number in range(first, last + 1)
        ]
        return "\n".join([*shown, f"({wanted.path} has {len(lines)} lines)"])

    def search_code(self, wanted: Search) -> str:
        matches = self._matches(wanted.text, self._folders[wanted.version])
        shown = list(islice(matches, MOST_MATCHES))
        if not shown:
            return f"Nothing contains {wanted.text!r}."
        if hidden := sum(1 for _ in matches):
            shown.append(f"({hidden} more, so search for something longer)")
        return "\n".join(shown)

    def prove(self, claim: Claim) -> str:
        self._line(claim.path, claim.line)
        rule = self._line(claim.rule_path, claim.rule_line)
        names = {
            "path": self._name(claim.path),
            "rule_path": self._name(claim.rule_path),
        }
        claim = claim.model_copy(update=names)
        self.tell(f"testing: {claim.claim}")
        try:
            proof = self._prove(claim.test, claim.prediction)
        except ValueError as error:
            raise ToolError(str(error)) from error
        self.verdicts.append(proof.verdict)
        self.tell(f"{proof.verdict}. {proof.reason}")
        if proof.verdict is Verdict.PROVEN:
            self.findings.append(Finding(claim, rule, proof))
        runs = {"Old code": proof.before, "New code": proof.after}
        said = [f"{name}: {_describe(run)}" for name, run in runs.items() if run]
        return "\n".join([f"{proof.verdict.capitalize()}. {proof.reason}", *said])

    def _matches(self, text: str, folder: Path) -> Iterator[str]:
        for file in sorted(folder.rglob("*")):
            path = file.relative_to(folder)
            if path.parts[0] == ".git" or not file.is_file(follow_symlinks=False):
                continue
            for number, line in enumerate(_read(file).splitlines(), 1):
                if text in line:
                    yield f"{path.as_posix()}:{number}: {_cut(line.strip())}"

    def _name(self, path: str) -> str:
        """The path as GitHub writes it, so "shop.py" for "./shop.py"."""
        return self._file(path, "new").relative_to(self._folders["new"]).as_posix()

    def _line(self, path: str, number: int) -> str:
        line = "".join(self._lines(path, "new")[number - 1 : number]).strip()
        if not line:
            raise ToolError(f"There is nothing at {path}:{number} in the new code.")
        return _cut(line)

    def _lines(self, path: str, version: Literal["new", "old"]) -> list[str]:
        file = self._file(path, version)
        # The model picked this path, and the pull request may have talked it into it.
        if not file.is_relative_to(self._folders[version]) or not file.is_file():
            raise ToolError(f"There is no file {path} in the {version} code.")
        return _read(file).splitlines()

    def _file(self, path: str, version: Literal["new", "old"]) -> Path:
        # A test sees the project in /code, so models tend to use that name here too.
        return (self._folders[version] / path.removeprefix("/code/")).resolve()


def _read(file: Path) -> str:
    with file.open("rb") as opened:
        return opened.read(LONGEST_FILE).decode(errors="replace")


def _cut(line: str) -> str:
    return line if len(line) <= WIDEST else f"{line[: WIDEST - 3]}..."


def _describe(run: Run) -> str:
    return f"{run.outcome}\n{run.error}".strip()
