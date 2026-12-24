from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Self

import httpx
from pydantic import AliasPath, BaseModel, Field, TypeAdapter, ValidationError

from confute.pull_request import PullRequestRef

_ERRORS = {
    401: "GitHub did not accept GITHUB_TOKEN. It may have expired.",
    404: "GitHub has no such pull request, or it is private and needs a GITHUB_TOKEN.",
}


class GitHubError(Exception):
    """Something the person running the command can read and act on."""


class PullRequest(BaseModel, frozen=True):
    title: str
    author: str = Field(validation_alias=AliasPath("user", "login"))
    base: str = Field(validation_alias=AliasPath("base", "ref"))
    head: str = Field(validation_alias=AliasPath("head", "ref"))
    additions: int
    deletions: int
    changed_files: int


class ChangedFile(BaseModel, frozen=True):
    path: str = Field(validation_alias="filename")
    status: str
    additions: int
    deletions: int


class GitHub:
    """Read-only access to pull requests through the REST API."""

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
        return _parse(PullRequest, self._get(_path(ref)))

    def changed_files(self, ref: PullRequestRef) -> Iterator[ChangedFile]:
        url: str | None = f"{_path(ref)}/files?per_page=100"
        while url:
            page = self._get(url)
            yield from _parse(list[ChangedFile], page)
            url = page.links.get("next", {}).get("url")

    def _get(self, url: str) -> httpx.Response:
        try:
            response = self._http.get(url)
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
    return _ERRORS.get(status, f"GitHub answered with HTTP {status}.")
