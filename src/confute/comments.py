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
    if review.findings:
        files = list(github.changed_files(ref))
        text = "Confute found something, and each comment has the test that proves it."
        comments: list[NewComment] = []
        for finding in review.findings:
            line = _nearest_line(finding.claim, files)
            body = _write(finding, line)
            if line is None:
                text += f"\n\n{body}"
            else:
                comments.append(
                    {"path": finding.claim.path, "line": line, "body": body}
                )
        github.post_review(ref, pull.head_commit, text, comments)
        yield f"New on the pull request: {len(review.findings)}."
    for claim in review.fixed:
        comment = earlier[claim]
        github.edit_comment(ref, comment.id, _fixed(comment.body, pull.head_commit))
    if review.fixed:
        yield f"Marked as fixed: {len(review.fixed)}."


def _nearest_line(claim: Claim, files: Iterable[ChangedFile]) -> int | None:
    """GitHub takes comments only on lines that it shows in the diff."""
    shown = [line for file in files if file.path == claim.path for line in file.lines()]
    return min(shown, key=lambda line: abs(line - claim.line), default=None)


def _write(finding: Finding, line: int | None) -> str:
    claim, proof = finding.claim, finding.proof
    where = "" if line == claim.line else f"In {claim.path}, line {claim.line}: "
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
    return "\n\n".join(parts)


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
