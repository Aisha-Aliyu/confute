"""Comments on a pull request: posts what was proven, and remembers it."""

import re
from collections.abc import Iterable, Iterator, Mapping

from confute.github import ChangedFile, Comment, GitHub, NewComment, PullRequest
from confute.proof import check_prediction
from confute.pull_request import PullRequestRef
from confute.review import Review
from confute.tools import Claim, Finding

LONGEST_ERROR = 2_000

# The last line of a comment holds the whole claim. GitHub doesn't show it.
_HIDDEN = re.compile(r"\n+<!-- confute (\{.*\}) -->\s*\Z")


def earlier_claims(github: GitHub, ref: PullRequestRef) -> dict[Claim, Comment]:
    """What Confute reported on this pull request before, unless it was fixed."""
    me = github.login()
    # Anyone can write a comment that looks like ours, for example to make the agent
    # believe that a bug is known already.
    ours = [comment for comment in github.comments(ref) if comment.author == me]
    return {claim: comment for comment in ours if (claim := _read(comment.body))}


def publish(
    github: GitHub,
    ref: PullRequestRef,
    pull: PullRequest,
    review: Review,
    earlier: Mapping[Claim, Comment],
) -> Iterator[str]:
    """Post all new findings at once, and mark the old ones that are gone."""
    if not (review.findings or review.fixed):
        return
    if github.pull_request(ref).head_commit != pull.head_commit:
        yield "Nothing was posted, because the pull request has new commits by now."
        return
    files = list(github.changed_files(ref))
    spots = [
        (finding, _nearest_spot(finding.claim, files)) for finding in review.findings
    ]
    comments = [_write(finding, *spot) for finding, spot in spots if spot]
    if comments:
        text = "Confute found something, and each comment has the test that proves it."
        github.post_review(ref, pull.head_commit, text, comments)
        yield f"New on the pull request: {len(comments)}."
    if left := len(review.findings) - len(comments):
        reason = "because GitHub shows no line of this change"
        yield f"Not on the pull request: {left}, {reason}."
    # These come last. If this fails, the next review can find out again what is fixed.
    for claim in review.fixed:
        comment = earlier[claim]
        github.edit_comment(ref, comment.id, _fixed(comment.body, pull.head_commit))
    if review.fixed:
        yield f"Marked as fixed: {len(review.fixed)}."


def _nearest_spot(claim: Claim, files: Iterable[ChangedFile]) -> tuple[str, int] | None:
    """Where to comment, since GitHub only takes lines that it shows in the diff."""

    def distance(spot: tuple[str, int]) -> tuple[bool, bool, int]:
        path, line = spot
        return path != claim.path, not path.endswith(".py"), abs(line - claim.line)

    spots = [(file.path, line) for file in files for line in file.lines()]
    return min(spots, key=distance, default=None)


def _write(finding: Finding, path: str, line: int) -> NewComment:
    claim, proof = finding.claim, finding.proof
    exact = (path, line) == (claim.path, claim.line)
    where = "" if exact else f"In {claim.path}, line {claim.line}: "
    rule = f"{claim.rule_path}, line {claim.rule_line}"
    parts = [
        _plain(where + claim.claim),
        f"{_plain(rule)}, says what should happen:",
        _block(finding.rule),
        _plain(proof.reason),
        _block(proof.after.error[:LONGEST_ERROR]),
        "<details>\n<summary>The test</summary>",
        _block(claim.test.strip(), "python"),
        "</details>",
        _hide(claim),
    ]
    return {"path": path, "line": line, "body": "\n\n".join(parts)}


def _hide(claim: Claim) -> str:
    # Without this sign, nothing in the claim can end the hidden part.
    data = claim.model_dump_json().replace(">", r"\u003e")
    return f"<!-- confute {data} -->"


def _read(body: str) -> Claim | None:
    hidden = _HIDDEN.search(body)
    if not hidden:
        return None
    try:
        claim = Claim.model_validate_json(hidden[1])
        check_prediction(claim.prediction)
    except ValueError:  # somebody edited it
        return None
    return claim


def _fixed(body: str, commit: str) -> str:
    return f"Fixed in {commit}, where the test passes.\n\n{_HIDDEN.sub('', body)}"


def _plain(text: str) -> str:
    """Show text from a stranger as it is, without links, pictures or mentions."""
    escaped = re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)
    # GitHub reacts to "@amina", "#1", ":tada:" and "owner/repo/issues/1" even when they
    # are escaped, and leaves a mark on that issue. An invisible character stops that.
    # For formulas between dollar signs it takes a tag.
    quiet = re.sub(r"([@#:]|/(?=\d))", "\\1\N{WORD JOINER}", escaped)
    return quiet.replace(r"\$", "<span>$</span>")


def _block(text: str, language: str = "") -> str:
    ticks = max(map(len, re.findall("`+", text)), default=0)
    fence = "`" * max(3, ticks + 1)
    return f"{fence}{language}\n{text}\n{fence}"
