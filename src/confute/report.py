from collections import Counter
from collections.abc import Iterator

from confute.review import Review
from confute.tools import Finding


def report(review: Review) -> Iterator[str]:
    """The review as lines for a terminal."""
    if not review.findings:
        yield "No bug proven."
    for number, finding in enumerate(review.findings, 1):
        if number > 1:
            yield ""
        yield from _finding(number, finding)
    yield ""
    for claim in review.known:
        yield f"Still there: {claim.path}:{claim.line} {claim.claim}"
    for claim in review.fixed:
        yield f"Fixed: {claim.path}:{claim.line} {claim.claim}"
    yield _summary(review)
    if review.investigation.stopped:
        yield f"This review is partial. {review.investigation.stopped}"


def _finding(number: int, finding: Finding) -> Iterator[str]:
    claim = finding.claim
    yield f"{number}. {claim.path}:{claim.line}"
    yield f"   {claim.claim}"
    yield ""
    yield f"   {claim.rule_path}:{claim.rule_line} says: {finding.rule}"
    yield f"   {finding.proof.reason}"
    for line in finding.proof.after.error.splitlines():
        yield f"   {line}"
    yield ""
    for line in claim.test.strip().splitlines():
        yield f"   | {line}".rstrip()


def _summary(review: Review) -> str:
    counts = Counter(review.verdicts)
    tried = ", ".join(f"{count} {verdict}" for verdict, count in counts.items())
    work = review.investigation
    cost = "unknown" if work.cost is None else f"${work.cost:.2f}"
    if work.cost is None and work.tokens:
        cost += f", {work.tokens:,} tokens"
    if work.steps:
        cost += f" in {work.steps} steps"
    return f"Claims tested: {tried or 'none'}. Cost: {cost}."
