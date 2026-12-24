from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Self

import httpx
from pydantic import AliasPath, BaseModel, Field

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
        return PullRequest.model_validate_json(self._get(_path(ref)).content)

    def changed_files(self, ref: PullRequestRef) -> Iterator[ChangedFile]:
        url: str | None = f"{_path(ref)}/files?per_page=100"
        while url:
            page = self._get(url)
            for item in page.json():
                yield ChangedFile.model_validate(item)
            url = page.links.get("next", {}).get("url")

    def _get(self, url: str) -> httpx.Response:
        try:
            response = self._http.get(url)
        except httpx.RequestError as error:
            # The error's own text can quote the headers, and one of them is the token.
            raise GitHubError(
                f"Could not reach GitHub ({type(error).__name__})."
            ) from error
        if response.is_error:
            raise GitHubError(_explain(response))
        return response


def _path(ref: PullRequestRef) -> str:
    return f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}"


def _explain(response: httpx.Response) -> str:
    status = response.status_code
    if status in {403, 429} and response.headers.get("x-ratelimit-remaining") == "0":
        reset = datetime.fromtimestamp(int(response.headers["x-ratelimit-reset"]), UTC)
        return (
            f"GitHub's rate limit is used up until {reset:%H:%M} UTC."
            " Setting GITHUB_TOKEN raises it."
        )
    return _ERRORS.get(status, f"GitHub answered with HTTP {status}.")
