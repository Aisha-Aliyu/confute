import asyncio
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from secrets import token_hex

from confute.agent import AgentError, Investigation, investigate
from confute.change import Change, Touched, Use, find_uses, read_change
from confute.checkout import Checkout
from confute.errors import ReadableError
from confute.github import PullRequest
from confute.proof import Proof, Verdict, prove, still_fails
from confute.sandbox import Sandbox
from confute.tools import Claim, Finding, Tools

LONGEST_DESCRIPTION = 5_000
LONGEST_MAP = 20_000
LONGEST_DIFF = 60_000
MOST_USES = 10


@dataclass(frozen=True, slots=True)
class Review:
    findings: list[Finding]
    verdicts: list[Verdict]  # one for each claim the agent tried to prove
    investigation: Investigation
    known: list[Claim] = field(default_factory=list)  # from before, and still there
    fixed: list[Claim] = field(default_factory=list)  # from before, and gone


def review(
    pull: PullRequest,
    code: Checkout,
    model: str,
    budget: float,
    tell: Callable[[str], None],
    earlier: Iterable[Claim] = (),
) -> Review:
    change = read_change(code)
    before, after = Sandbox(code.before), Sandbox(code.after)

    def run(test: str, prediction: str) -> Proof:
        return prove(test, prediction, before.run, after.run)

    known: list[Claim] = []
    fixed: list[Claim] = []
    for claim in earlier:
        tell(f"testing again: {claim.claim}")
        fails = still_fails(claim.test, claim.prediction, after.run)
        if fails is not None:
            (known if fails else fixed).append(claim)

    tools = Tools(code, run, tell)
    uses = find_uses(code.after, change.touched)
    text = brief(pull, change, uses, code.diff(), known)
    try:
        investigation = asyncio.run(investigate(text, tools, model, budget))
    except ReadableError as error:
        # What the tests said before the failure is still true.
        investigation = Investigation(stopped=str(error))
    if investigation.stopped and not (tools.verdicts or known or fixed):
        raise AgentError(investigation.stopped)
    return Review(tools.findings, tools.verdicts, investigation, known, fixed)


def brief(
    pull: PullRequest,
    change: Change,
    uses: dict[Touched, list[Use]],
    diff: str,
    known: Sequence[Claim] = (),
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
        "known": "\n".join(f"{bug.path}:{bug.line} {bug.claim}" for bug in known),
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
