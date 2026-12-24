import re
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Self, TypedDict

import httpx
from pydantic import AliasPath, BaseModel, Field, TypeAdapter, ValidationError

from confute.errors import ReadableError
from confute.pull_request import PullRequestRef

_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
_ERRORS = {
    401: "GitHub did not accept GITHUB_TOKEN. It is missing, wrong or expired.",
    404: "GitHub has no such pull request, or it is private and needs a GITHUB_TOKEN.",
}


class GitHubError(ReadableError): ...


# These are handed to git, where a value starting with a dash would be an option.
type CommitId = Annotated[str, Field(pattern=r"^[0-9a-f]{40,64}$")]


class PullRequest(BaseModel, frozen=True):
    title: str
    description: str | None = Field(default=None, validation_alias="body")
    author: str = Field(validation_alias=AliasPath("user", "login"))
    base: str = Field(validation_alias=AliasPath("base", "ref"))
    base_commit: CommitId = Field(validation_alias=AliasPath("base", "sha"))
    head: str = Field(validation_alias=AliasPath("head", "ref"))
    head_commit: CommitId = Field(validation_alias=AliasPath("head", "sha"))
    is_private: bool = Field(validation_alias=AliasPath("base", "repo", "private"))
    additions: int
    deletions: int
    changed_files: int


class ChangedFile(BaseModel, frozen=True):
    path: str = Field(validation_alias="filename")
    status: str
    additions: int
    deletions: int
    patch: str = ""  # GitHub leaves it out when it is very long

    def lines(self) -> Iterator[int]:
        """The lines of the new version that GitHub shows in the diff."""
        for first, count in _HUNK.findall(self.patch):
            yield from range(int(first), int(first) + int(count or 1))


class Comment(BaseModel, frozen=True):
    id: int
    author: str = Field(default="", validation_alias=AliasPath("user", "login"))
    body: str


class NewComment(TypedDict):
    path: str
    line: int
    body: str


class _Comparison(BaseModel, frozen=True):
    merge_base: CommitId = Field(validation_alias=AliasPath("merge_base_commit", "sha"))


class _Viewer(BaseModel, frozen=True):
    login: str = Field(validation_alias=AliasPath("data", "viewer", "login"))


class _Problem(BaseModel, frozen=True):
    message: str


class GitHub:
    """Pull requests on GitHub, and comments on them."""

    def __init__(
        self, token: str = "", transport: httpx.BaseTransport | None = None
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "confute",
            "X-GitHub-Api-Version": "2026-03-10",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._http = httpx.Client(
            base_url="https://api.github.com",
            headers=headers,
            timeout=15,
            follow_redirects=True,  # renamed repositories answer with a redirect
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def pull_request(self, ref: PullRequestRef) -> PullRequest:
        return _parse(PullRequest, self._ask("GET", _path(ref)))

    def changed_files(self, ref: PullRequestRef) -> Iterator[ChangedFile]:
        return self._pages(list[ChangedFile], f"{_path(ref)}/files?per_page=100")

    def comments(self, ref: PullRequestRef) -> Iterator[Comment]:
        """The comments on lines of the code."""
        return self._pages(list[Comment], f"{_path(ref)}/comments?per_page=100")

    def merge_base(self, ref: PullRequestRef, pull: PullRequest) -> str:
        """The commit the branch grew out of. Its base may have moved on since."""
        commits = f"{pull.base_commit}...{pull.head_commit}"
        url = f"/repos/{ref.owner}/{ref.repo}/compare/{commits}?per_page=1"
        return _parse(_Comparison, self._ask("GET", url)).merge_base

    def login(self) -> str:
        """Whose token this is. In a workflow, only GraphQL has the answer."""
        question = {"query": "{ viewer { login } }"}
        return _parse(_Viewer, self._ask("POST", "/graphql", question)).login

    def post_review(
        self,
        ref: PullRequestRef,
        commit: str,
        text: str,
        comments: Sequence[NewComment],
    ) -> None:
        """Post everything together, so that people get one message about it."""
        review = {
            "commit_id": commit,
            "event": "COMMENT",
            "body": text,
            "comments": [{"side": "RIGHT", **comment} for comment in comments],
        }
        self._ask("POST", f"{_path(ref)}/reviews", review)

    def edit_comment(self, ref: PullRequestRef, number: int, text: str) -> None:
        url = f"/repos/{ref.owner}/{ref.repo}/pulls/comments/{number}"
        self._ask("PATCH", url, {"body": text})

    def _pages[Item](self, shape: type[list[Item]], start: str) -> Iterator[Item]:
        url: str | None = start
        while url:
            page = self._ask("GET", url)
            yield from _parse(shape, page)
            url = page.links.get("next", {}).get("url")

    def _ask(
        self, method: str, url: str, data: dict[str, Any] | None = None
    ) -> httpx.Response:
        try:
            response = self._http.request(method, url, json=data)
        except httpx.RequestError as error:
            # The error can quote the headers, and one of them is the token. So keep it
            # out of the message, and out of any traceback too.
            raise GitHubError(
                f"Could not reach GitHub ({type(error).__name__})."
            ) from None
        if response.is_error:
            raise GitHubError(_explain(response))
        return response


def _path(ref: PullRequestRef) -> str:
    return f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}"


def _parse[Shape](shape: type[Shape], page: httpx.Response) -> Shape:
    try:
        return TypeAdapter(shape).validate_json(page.content)
    except ValidationError as error:
        raise GitHubError(
            "GitHub sent an answer Confute does not understand."
        ) from error


def _explain(response: httpx.Response) -> str:
    status, headers = response.status_code, response.headers
    reset = headers.get("x-ratelimit-reset", "")
    used_up = status in {403, 429} and headers.get("x-ratelimit-remaining") == "0"
    if used_up and reset.isdecimal():
        return (
            f"GitHub's rate limit is used up until"
            f" {datetime.fromtimestamp(int(reset), UTC):%H:%M} UTC."
            " Setting GITHUB_TOKEN raises it."
        )
    if status in _ERRORS:
        return _ERRORS[status]
    try:
        problem = _Problem.model_validate_json(response.content).message
    except ValidationError:
        problem = ""
    return f"GitHub answered with HTTP {status}. {problem}".strip()
