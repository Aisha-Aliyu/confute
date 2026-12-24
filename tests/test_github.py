import traceback
from datetime import UTC, datetime

import httpx
import pytest
from fake_github import FILES, FILES_PATH, PULL, PULL_PATH, FakeGitHub

from confute.github import GitHub, GitHubError
from confute.pull_request import PullRequestRef

REF = PullRequestRef("amina", "shop", 7)
NO_REQUESTS_LEFT = {
    "X-RateLimit-Remaining": "0",
    "X-RateLimit-Reset": str(
        int(datetime(2026, 12, 24, 13, 5, tzinfo=UTC).timestamp())
    ),
}


def test_reads_a_pull_request() -> None:
    with GitHub(transport=FakeGitHub()) as github:
        pull = github.pull_request(REF)

    assert pull.title == "Round totals to whole kobo"
    assert (pull.author, pull.head, pull.base) == ("amina", "round-totals", "main")
    assert (pull.additions, pull.deletions, pull.changed_files) == (14, 3, 2)


def test_finds_the_commit_the_branch_grew_out_of() -> None:
    with GitHub(transport=FakeGitHub()) as github:
        assert github.merge_base(REF, github.pull_request(REF)) == "c" * 40


def test_refuses_a_commit_id_that_git_could_take_for_an_option() -> None:
    head = PULL["head"] | {"sha": "--upload-pack=touch /tmp/owned"}
    crafted = httpx.Response(200, json=PULL | {"head": head})

    with (
        GitHub(transport=FakeGitHub({PULL_PATH: crafted})) as github,
        pytest.raises(GitHubError, match="does not understand"),
    ):
        github.pull_request(REF)


def test_reads_every_page_of_files() -> None:
    second_page = f"{FILES_PATH}&page=2"
    link = f'<https://api.github.com{second_page}>; rel="next"'
    fake = FakeGitHub(
        {
            FILES_PATH: httpx.Response(200, json=FILES[:1], headers={"Link": link}),
            second_page: httpx.Response(200, json=FILES[1:]),
        }
    )

    with GitHub(transport=fake) as github:
        paths = [file.path for file in github.changed_files(REF)]

    assert paths == ["shop/totals.py", "tests/test_totals.py"]


def test_follows_a_renamed_repository() -> None:
    fake = FakeGitHub(
        {
            PULL_PATH: httpx.Response(
                301, headers={"Location": "/repositories/9/pulls/7"}
            ),
            "/repositories/9/pulls/7": httpx.Response(200, json=PULL),
        }
    )

    with GitHub(transport=fake) as github:
        assert github.pull_request(REF).author == "amina"


def test_sends_the_token_only_when_there_is_one() -> None:
    fake = FakeGitHub()

    with GitHub("secret", transport=fake) as github:
        github.pull_request(REF)
    with GitHub(transport=fake) as github:
        github.pull_request(REF)

    with_token, without_token = fake.requests
    assert with_token.headers["Authorization"] == "Bearer secret"
    assert "Authorization" not in without_token.headers


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (httpx.Response(401), "did not accept GITHUB_TOKEN"),
        (httpx.Response(404), "no such pull request, or it is private"),
        (httpx.Response(502), "HTTP 502"),
        (httpx.Response(403), "HTTP 403"),
        (httpx.Response(403, headers=NO_REQUESTS_LEFT), "used up until 13:05 UTC"),
        (httpx.Response(403, headers={"X-RateLimit-Remaining": "0"}), "HTTP 403"),
        (httpx.Response(404, headers=NO_REQUESTS_LEFT), "no such pull request"),
    ],
)
def test_explains_what_went_wrong(answer: httpx.Response, message: str) -> None:
    with (
        GitHub(transport=FakeGitHub({PULL_PATH: answer})) as github,
        pytest.raises(GitHubError, match=message),
    ):
        github.pull_request(REF)


def test_refuses_an_answer_in_another_shape() -> None:
    # A login page on public Wi-Fi answers with HTTP 200 as well.
    login_page = httpx.Response(200, html="<h1>Welcome to the airport</h1>")
    no_list = httpx.Response(200, json={})
    fake = FakeGitHub({PULL_PATH: login_page, FILES_PATH: no_list})

    with GitHub(transport=fake) as github:
        with pytest.raises(GitHubError, match="does not understand"):
            github.pull_request(REF)
        with pytest.raises(GitHubError, match="does not understand"):
            list(github.changed_files(REF))


def test_connection_errors_never_repeat_the_token() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.LocalProtocolError("Illegal header value b'Bearer secret'")

    with (
        GitHub("secret", transport=httpx.MockTransport(refuse)) as github,
        pytest.raises(GitHubError) as error,
    ):
        github.pull_request(REF)

    assert "secret" not in "".join(traceback.format_exception(error.value))
