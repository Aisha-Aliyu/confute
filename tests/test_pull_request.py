import pytest

from confute.pull_request import PullRequestRef


@pytest.mark.parametrize(
    "text",
    [
        "https://github.com/pallets/flask/pull/5917",
        "https://github.com/pallets/flask/pull/5917/files",
        "https://github.com/pallets/flask/pull/5917?diff=split#discussion_r1",
        "pallets/flask#5917",
        "  pallets/flask#5917\n",
    ],
)
def test_reads_links_and_short_references(text: str) -> None:
    assert PullRequestRef.parse(text) == PullRequestRef("pallets", "flask", 5917)


def test_allows_dots_dashes_and_underscores_in_names() -> None:
    assert (
        str(PullRequestRef.parse("acme_corp/my-site.io#1")) == "acme_corp/my-site.io#1"
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "pallets/flask",
        "pallets/flask#",
        "pallets/flask#0",
        "pallets/flask#-1",
        "pallets/flask#12a",
        "pallets/flask#1\u0662",  # the second digit is Arabic
        "p\u0430llets/flask#1",  # the first a is Cyrillic
        "pallets/flask/docs#1",
        "pallets/..#1",  # would climb out of the repository in an API path
        "https://github.com/pallets/flask/issues/5917",
        "https://github.com/pallets/flask/pull/5917abc",
        "http://github.com/pallets/flask/pull/5917",
        "https://github-com/pallets/flask/pull/5917",
        "https://gitlab.com/pallets/flask/pull/5917",
        "https://github.com.evil.example/pallets/flask/pull/5917",
        "https://github.com@evil.example/pallets/flask/pull/5917",
    ],
)
def test_rejects_anything_else(text: str) -> None:
    with pytest.raises(ValueError, match="expected https://github"):
        PullRequestRef.parse(text)
