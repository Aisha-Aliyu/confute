import argparse
import os
import sys
from collections.abc import Iterator, Sequence
from importlib.metadata import version

import httpx

from confute.change import Touched, Use, find_uses, read_change
from confute.checkout import CheckoutError, check_out
from confute.github import GitHub, GitHubError
from confute.pull_request import PullRequestRef

SHOWN_USES = 5


def main(
    argv: Sequence[str] | None = None, transport: httpx.BaseTransport | None = None
) -> int:
    arguments = _parser().parse_args(argv)
    try:
        with GitHub(_token(), transport) as github:
            for line in arguments.command(github, arguments.pull_request):
                print(_printable(line))
    except (GitHubError, CheckoutError) as error:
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
    for name, command, purpose in (
        ("show", _show, "print what a pull request changes"),
        ("map", _map, "print the functions it touches and where they are used"),
    ):
        subparser = commands.add_parser(name, help=purpose)
        subparser.set_defaults(command=command)
        subparser.add_argument(
            "pull_request",
            type=_reference,
            help="a pull request link, or OWNER/REPO#NUMBER",
        )
    return parser


def _token() -> str:
    return os.environ.get("GITHUB_TOKEN", "").strip()


def _reference(text: str) -> PullRequestRef:
    try:
        return PullRequestRef.parse(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _show(github: GitHub, ref: PullRequestRef) -> Iterator[str]:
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


def _map(github: GitHub, ref: PullRequestRef) -> Iterator[str]:
    pull = github.pull_request(ref)
    before = github.merge_base(ref, pull)
    # Anyone can download a public repository, so git gets no token for one.
    token = _token() if pull.is_private else ""
    with check_out(ref, before, pull.head_commit, token) as code:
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


def _printable(text: str) -> str:
    """Drop control characters, so a crafted title cannot rewrite the terminal."""
    return "".join(char for char in text if char.isprintable())
