import argparse
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from importlib.metadata import version
from pathlib import Path

import httpx

from confute.change import Touched, Use, find_uses, read_change
from confute.checkout import Checkout, check_out
from confute.errors import ReadableError
from confute.github import GitHub, PullRequest
from confute.proof import check_prediction, prove
from confute.pull_request import PullRequestRef
from confute.sandbox import Run, Sandbox

SHOWN_USES = 5
# The newest Sonnet that our version of the SDK knows the price of.
MODEL = "claude-sonnet-5-5"
BUDGET = 1.0

type Command = Callable[[GitHub, argparse.Namespace], Iterator[str]]


def main(
    argv: Sequence[str] | None = None, transport: httpx.BaseTransport | None = None
) -> int:
    arguments = _parser().parse_args(argv)
    try:
        with GitHub(_token(), transport) as github:
            for line in arguments.command(github, arguments):
                print(_printable(line))
    except ReadableError as error:
        print(f"confute: {_printable(str(error))}", file=sys.stderr)
        return 1
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="confute",
        description="Reviews pull requests and proves the bugs it reports.",
    )
    parser.add_argument(
        "--version", action="version", version=f"confute {version('confute')}"
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    def add(name: str, command: Command, purpose: str) -> argparse.ArgumentParser:
        subparser = commands.add_parser(name, help=purpose)
        subparser.set_defaults(command=command)
        subparser.add_argument(
            "pull_request",
            type=_reference,
            help="a pull request link, or OWNER/REPO#NUMBER",
        )
        return subparser

    add("show", _show, "print what a pull request changes")
    add("map", _map, "print the functions it touches and where they are used")
    prove = add("prove", _prove, "run a test of yours on the code before and after")
    prove.add_argument(
        "test", type=_test, help="a file with one pytest test that the bug makes fail"
    )
    prove.add_argument(
        "--expect",
        required=True,
        type=_prediction,
        metavar="ERROR",
        help="part of the error you predict, like 'assert 90 == 100'",
    )
    review = add("review", _review, "look for bugs and print the ones it can prove")
    review.add_argument("--model", default=MODEL, help="the model to use (%(default)s)")
    review.add_argument(
        "--budget",
        default=BUDGET,
        type=_dollars,
        metavar="DOLLARS",
        help="stop when the model has cost this much (%(default)s)",
    )
    review.add_argument(
        "--comment",
        action="store_true",
        help="also post what it proves on the pull request",
    )
    return parser


def _token() -> str:
    return os.environ.get("GITHUB_TOKEN", "").strip()


def _reference(text: str) -> PullRequestRef:
    try:
        return PullRequestRef.parse(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _test(path: str) -> str:
    try:
        return Path(path).read_text("utf-8")
    except (OSError, ValueError) as error:
        raise argparse.ArgumentTypeError(f"can't read {path}: {error}") from error


def _prediction(text: str) -> str:
    try:
        return check_prediction(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _dollars(text: str) -> float:
    amount = float(text)
    if not 0 < amount < 1000:
        raise argparse.ArgumentTypeError("a budget is more than 0 and less than 1000")
    return amount


def _check_out(
    github: GitHub, ref: PullRequestRef, pull: PullRequest
) -> AbstractContextManager[Checkout]:
    # Anyone can download a public repository, so git gets no token for one.
    token = _token() if pull.is_private else ""
    return check_out(ref, github.merge_base(ref, pull), pull.head_commit, token)


def _show(github: GitHub, arguments: argparse.Namespace) -> Iterator[str]:
    ref = arguments.pull_request
    pull = github.pull_request(ref)
    files = list(github.changed_files(ref))
    yield f"{ref}: {pull.title}"
    yield f"{pull.head} into {pull.base}, by {pull.author}"
    yield f"Files changed: {pull.changed_files} (+{pull.additions} -{pull.deletions})"
    yield ""
    for file in files:
        yield (
            f"  {file.status:<9} +{file.additions:<5} -{file.deletions:<5} {file.path}"
        )
    unlisted = pull.changed_files - len(files)
    if unlisted > 0:
        yield f"  and {unlisted} more that GitHub does not list"


def _map(github: GitHub, arguments: argparse.Namespace) -> Iterator[str]:
    ref = arguments.pull_request
    pull = github.pull_request(ref)
    with _check_out(github, ref, pull) as code:
        change = read_change(code)
        uses = find_uses(code.after, change.touched)
    yield f"{ref}: {pull.title}"
    if not change.touched and not change.skipped:
        yield "No Python code changed. Comments and documentation don't count."
    for item in change.touched:
        yield ""
        yield from _describe(item, uses[item])
    for path in change.skipped:
        yield ""
        yield f"skipped  {path}"
        yield "  It is not valid Python, or it is larger than 1 MB."


def _describe(item: Touched, uses: Sequence[Use]) -> Iterator[str]:
    was = "was at " if item.status == "removed" else ""
    yield f"{item.status:<8} {item.name or 'code outside any function'}"
    yield f"  {was}{item.path}:{item.line}"
    if not item.known_as:
        return
    yield f"  Uses by name: {len(uses)}"
    for use in uses[:SHOWN_USES]:
        inside = f" in {use.inside}" if use.inside else ""
        yield f"    {use.path}:{use.line}{inside}"
    if len(uses) > SHOWN_USES:
        yield f"    and {len(uses) - SHOWN_USES} more"


def _prove(github: GitHub, arguments: argparse.Namespace) -> Iterator[str]:
    ref = arguments.pull_request
    pull = github.pull_request(ref)
    yield f"{ref}: {pull.title}"
    with _check_out(github, ref, pull) as code:
        before, after = Sandbox(code.before), Sandbox(code.after)
        proof = prove(arguments.test, arguments.expect, before.run, after.run)
    yield ""
    if proof.before:
        yield f"old code  {_say(proof.before)}"
    yield f"new code  {_say(proof.after)}"
    yield ""
    yield f"{proof.verdict.capitalize()}. {proof.reason}"


def _review(github: GitHub, arguments: argparse.Namespace) -> Iterator[str]:
    # Loading the agent takes half a second that the other commands can do without.
    from confute.agent import AgentError
    from confute.comments import earlier_claims, publish
    from confute.report import report
    from confute.review import review

    ref = arguments.pull_request
    pull = github.pull_request(ref)
    earlier = earlier_claims(github, ref) if arguments.comment else {}
    yield f"{ref}: {pull.title}"
    with _check_out(github, ref, pull) as code:
        result = review(pull, code, arguments.model, arguments.budget, _tell, earlier)
    stopped = result.investigation.stopped
    if stopped and not (result.verdicts or result.known or result.fixed):
        raise AgentError(stopped)
    yield ""
    yield from report(result)
    if arguments.comment:
        yield from publish(github, ref, pull, result, earlier)


def _tell(text: str) -> None:
    """Show progress without mixing it into the result."""
    print(_printable(text), file=sys.stderr, flush=True)


def _say(run: Run) -> str:
    first_line = run.error.partition("\n")[0]
    return f"{run.outcome}  {first_line}".rstrip()


def _printable(text: str) -> str:
    """Drop control characters, so a crafted title cannot rewrite the terminal."""
    return "".join(char for char in text.expandtabs() if char.isprintable())
