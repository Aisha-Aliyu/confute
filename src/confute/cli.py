import argparse
import os
import sys
from collections.abc import Iterator, Sequence
from importlib.metadata import version

import httpx

from confute.github import ChangedFile, GitHub, GitHubError, PullRequest
from confute.pull_request import PullRequestRef


def main(
    argv: Sequence[str] | None = None, transport: httpx.BaseTransport | None = None
) -> int:
    ref = _parser().parse_args(argv).pull_request
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    try:
        with GitHub(token, transport) as github:
            pull = github.pull_request(ref)
            files = list(github.changed_files(ref))
    except GitHubError as error:
        print(f"confute: {error}", file=sys.stderr)
        return 1
    for line in _summary(ref, pull, files):
        print(_printable(line))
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
    show = commands.add_parser("show", help="print what a pull request changes")
    show.add_argument(
        "pull_request",
        type=_reference,
        help="a pull request link, or OWNER/REPO#NUMBER",
    )
    return parser


def _reference(text: str) -> PullRequestRef:
    try:
        return PullRequestRef.parse(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _summary(
    ref: PullRequestRef, pull: PullRequest, files: Sequence[ChangedFile]
) -> Iterator[str]:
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


def _printable(text: str) -> str:
    """Drop control characters, so a crafted title cannot rewrite the terminal."""
    return "".join(char for char in text if char.isprintable())
