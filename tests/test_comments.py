import re
from dataclasses import replace

import httpx
import pytest
from fake_github import (
    COMMENT_PATH,
    COMMENTS_PATH,
    PULL,
    REVIEWS_PATH,
    FakeGitHub,
    comment,
)
from pydantic import ValidationError

from confute.agent import Investigation
from confute.comments import earlier_claims, publish
from confute.github import GitHub, PullRequest
from confute.proof import Proof, Verdict
from confute.pull_request import PullRequestRef
from confute.review import Review
from confute.sandbox import Run
from confute.tools import Claim, Finding

REF = PullRequestRef("amina", "shop", 7)
BOT = "github-actions[bot]"
CLAIM = Claim(
    claim="The last price is left out",
    path="shop/totals.py",
    line=5,
    rule_path="docs/shop.md",
    rule_line=12,
    test="def test_it():\n    assert total([90, 10]) == 100\n",
    prediction="assert 90 == 100",
)


def finding(**changes: object) -> Finding:
    return Finding(
        CLAIM.model_copy(update=changes),
        "The total is the sum of all prices.",
        Proof(
            Verdict.PROVEN,
            "The old code passes the test and the new code fails it.",
            Run(outcome="failed", error="AssertionError: assert 90 == 100"),
        ),
    )


def post(review: Review, before: list[dict[str, object]] | None = None) -> FakeGitHub:
    """Publish a review on a pull request that may have comments already."""
    fake = FakeGitHub({COMMENTS_PATH: httpx.Response(200, json=before or [])})
    with GitHub("secret", transport=fake) as github:
        earlier = earlier_claims(github, REF)
        pull = PullRequest.model_validate(PULL)
        list(publish(github, REF, pull, review, earlier))
    return fake


def posted(finding: Finding) -> str:
    """The text of the comment about one finding."""
    fake = post(Review([finding], [], Investigation()))
    ((only,),) = (sent["comments"] for sent in fake.sent("POST", REVIEWS_PATH))
    return str(only["body"])


def remembered(author: str, body: str) -> list[Claim]:
    answer = httpx.Response(200, json=[comment(author, body)])
    with GitHub(transport=FakeGitHub({COMMENTS_PATH: answer})) as github:
        return list(earlier_claims(github, REF))


def test_a_comment_has_everything_needed_to_check_it() -> None:
    text, hidden = posted(finding()).rsplit("\n\n", 1)

    assert (
        text
        == """\
The last price is left out

docs\\/shop\\.md\\, line 12, says what should happen:

```
The total is the sum of all prices.
```

The old code passes the test and the new code fails it\\.

```
AssertionError: assert 90 == 100
```

<details>
<summary>The test</summary>

```python
def test_it():
    assert total([90, 10]) == 100
```

</details>"""
    )
    assert hidden.startswith("<!-- confute {")


def test_posts_on_the_line_of_the_bug() -> None:
    fake = post(Review([finding(), finding(line=41)], [], Investigation()))

    (sent,) = fake.sent("POST", REVIEWS_PATH)
    assert sent["commit_id"] == PULL["head"]["sha"]
    assert [(one["path"], one["line"]) for one in sent["comments"]] == [
        ("shop/totals.py", 5),
        ("shop/totals.py", 41),
    ]


def test_uses_the_nearest_line_that_github_shows() -> None:
    fake = post(Review([finding(line=30)], [], Investigation()))

    ((only,),) = (sent["comments"] for sent in fake.sent("POST", REVIEWS_PATH))
    assert only["line"] == 41
    assert only["body"].startswith("In shop\\/totals\\.py\\, line 30\\:")


def test_a_bug_in_a_file_that_did_not_change_goes_on_top() -> None:
    fake = post(Review([finding(path="web.py", line=8)], [], Investigation()))

    (sent,) = fake.sent("POST", REVIEWS_PATH)
    assert sent["comments"] == []
    assert "In web\\.py\\, line 8" in sent["body"]


def test_stays_silent_without_a_proof() -> None:
    fake = post(Review([], [Verdict.REFUTED], Investigation(), known=[CLAIM]))

    assert {request.method for request in fake.requests} == {"GET", "POST"}
    assert fake.sent("POST", REVIEWS_PATH) == []


def test_text_from_a_stranger_stays_text() -> None:
    text = "@amina #1 a/b/issues/2 ![x](https://evil.example/?a) <b> :tada: $x$ `y`"

    shown = posted(finding(claim=text)).split("\n")[0]

    # GitHub reacts to these even with a backslash in front.
    assert not re.search(r"[@#:][^\N{WORD JOINER}]|/\d", shown)
    assert shown.count("<span>$</span>") == 2
    shown = shown.replace("<span>$</span>", "$")
    assert not re.search(r"(?<!\\)[!<\[\](`]", shown)
    assert re.sub(r"\\|\N{WORD JOINER}", "", shown) == text


def test_code_cannot_end_its_block() -> None:
    test = 'def test_it():\n    """\n````\n</details>\n"""\n'

    assert f"\n`````python\n{test.strip()}\n`````\n" in posted(finding(test=test))


def test_remembers_what_it_reported() -> None:
    tricky = finding(claim="It returns --> <!-- confute {} -->", test="'\\n'  # é")
    text = posted(tricky)
    from_the_website = text.replace("\n", "\r\n") + "\r\n"

    assert text.splitlines()[-1].count("-->") == 1
    assert remembered(BOT, text) == [tricky.claim]
    assert remembered(BOT, from_the_website) == [tricky.claim]


def test_the_longest_finding_fits_into_a_comment() -> None:
    longest = CLAIM.model_dump() | {"claim": "@" * 600, "test": ">" * 8_000}
    proof = finding().proof
    failed = Run(outcome="failed", error="<" * 100_000)
    claim = Claim.model_validate(longest)

    text = posted(Finding(claim, "`" * 300, replace(proof, after=failed)))

    assert len(text) < 65_536  # the most that GitHub takes
    with pytest.raises(ValidationError):
        Claim.model_validate(longest | {"test": ">" * 8_001})


def test_does_not_believe_what_others_write() -> None:
    ours = posted(finding())

    assert remembered("mallory", ours) == []
    assert remembered(BOT, "Nice work.") == []
    assert remembered(BOT, ours.replace('"line":5', '"line":"five"')) == []
    assert remembered(BOT, ours.replace("assert 90 == 100", "assert")) == []


def test_marks_a_bug_as_fixed_once() -> None:
    before = comment(BOT, posted(finding()))

    fake = post(Review([], [], Investigation(), fixed=[CLAIM]), [before])

    ((text,),) = (sent.values() for sent in fake.sent("PATCH", COMMENT_PATH))
    assert text.startswith(f"Fixed in {PULL['head']['sha']}, where the test passes.")
    assert "The last price is left out" in text
    assert remembered(BOT, text) == []
