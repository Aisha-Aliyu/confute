import asyncio
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from secrets import token_hex

from confute.agent import Investigation, investigate
from confute.change import Change, Touched, Use, find_uses, read_change
from confute.checkout import Checkout
from confute.errors import ReadableError
from confute.github import PullRequest
from confute.proof import Proof, Verdict, prove
from confute.sandbox import Sandbox
from confute.tools import Finding, Tools

LONGEST_DESCRIPTION = 5_000
LONGEST_MAP = 20_000
LONGEST_DIFF = 60_000
MOST_USES = 10


@dataclass(frozen=True, slots=True)
class Review:
    findings: list[Finding]
    verdicts: list[Verdict]  # one for each claim the agent tried to prove
    investigation: Investigation


def review(
    pull: PullRequest,
    code: Checkout,
    model: str,
    budget: float,
    tell: Callable[[str], None],
) -> Review:
    change = read_change(code)
    before, after = Sandbox(code.before), Sandbox(code.after)

    def run(test: str, prediction: str) -> Proof:
        return prove(test, prediction, before.run, after.run)

    tools = Tools(code, run, tell)
    text = brief(pull, change, find_uses(code.after, change.touched), code.diff())
    try:
        investigation = asyncio.run(investigate(text, tools, model, budget))
    except ReadableError as error:
        if not tools.verdicts:
            raise
        # What was proven before the failure is still true.
        investigation = Investigation(stopped=str(error))
    return Review(tools.findings, tools.verdicts, investigation)


def brief(
    pull: PullRequest,
    change: Change,
    uses: dict[Touched, list[Use]],
    diff: str,
) -> str:
    """What the agent gets to see first."""
    touched = "\n".join(
        line for item in change.touched for line in _describe(item, uses[item])
    )
    # The author could write a closing tag, but can't guess this one.
    mark = token_hex(4)
    parts = {
        "title": pull.title,
        "description": _cut(pull.description or "", LONGEST_DESCRIPTION),
        "changed": _cut(touched, LONGEST_MAP),
        "diff": _cut(_code_first(diff), LONGEST_DIFF),
    }
    text = "\n\n".join(
        f"<{name}-{mark}>\n{part}\n</{name}-{mark}>" for name, part in parts.items()
    )
    return text.encode(errors="replace").decode()  # odd bytes in a path or a file


def _describe(item: Touched, uses: list[Use]) -> Iterator[str]:
    name = item.name or "code outside any function"
    yield f"{item.status} {name} at {item.path}:{item.line}"
    for use in uses[:MOST_USES]:
        yield f"  used at {use.path}:{use.line} {use.inside}".rstrip()
    if len(uses) > MOST_USES:
        yield f"  and in {len(uses) - MOST_USES} more places"


def _code_first(diff: str) -> str:
    """Move the tests and the documentation to the end, since a long diff gets cut."""

    def order(file: str) -> tuple[bool, bool]:
        name = file.partition("\n")[0].rstrip('"')
        return not name.endswith(".py"), "test" in name

    return "".join(sorted(re.split(r"^(?=diff --git )", diff, flags=re.M), key=order))


def _cut(text: str, length: int) -> str:
    if len(text) <= length:
        return text
    return f"{text[:length]}\n({len(text) - length} more characters are not shown)"
