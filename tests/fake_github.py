"""Stands in for api.github.com, so no test needs the network."""

import json
from typing import Any

import httpx

PULL_PATH = "/repos/amina/shop/pulls/7"
FILES_PATH = f"{PULL_PATH}/files?per_page=100"
COMMENTS_PATH = f"{PULL_PATH}/comments?per_page=100"
REVIEWS_PATH = f"{PULL_PATH}/reviews"
OUR_COMMENT = 41
COMMENT_PATH = f"/repos/amina/shop/pulls/comments/{OUR_COMMENT}"

PULL: dict[str, Any] = {
    "number": 7,
    "state": "open",
    "title": "Round totals to whole kobo",
    "user": {"login": "amina", "id": 1},
    "base": {"ref": "main", "sha": "a" * 40, "repo": {"private": False}},
    "head": {"ref": "round-totals", "sha": "b" * 40},
    "additions": 14,
    "deletions": 3,
    "changed_files": 2,
}
FILES: list[dict[str, Any]] = [
    {
        "filename": "shop/totals.py",
        "status": "modified",
        "additions": 4,
        "deletions": 3,
        "patch": "@@ -3,7 +3,8 @@ def total(prices):\n ...\n@@ -40 +41 @@\n-a\n+b",
    },
    {
        "filename": "tests/test_totals.py",
        "status": "added",
        "additions": 10,
        "deletions": 0,
    },
]


def comment(author: str, body: str) -> dict[str, Any]:
    return {"id": OUR_COMMENT, "user": {"login": author, "id": 2}, "body": body}


def compare_path(base: str, head: str) -> str:
    return f"/repos/amina/shop/compare/{base}...{head}?per_page=1"


class FakeGitHub(httpx.MockTransport):
    def __init__(self, answers: dict[str, httpx.Response] | None = None) -> None:
        super().__init__(self._answer)
        self.requests: list[httpx.Request] = []
        self.printed: list[str] = []
        self.answers = {
            PULL_PATH: httpx.Response(200, json=PULL),
            FILES_PATH: httpx.Response(200, json=FILES),
            COMMENTS_PATH: httpx.Response(200, json=[]),
            REVIEWS_PATH: httpx.Response(200, json={"id": 9}),
            COMMENT_PATH: httpx.Response(200, json={"id": OUR_COMMENT}),
            "/graphql": httpx.Response(
                200, json={"data": {"viewer": {"login": "github-actions[bot]"}}}
            ),
            compare_path("a" * 40, "b" * 40): httpx.Response(
                200, json={"merge_base_commit": {"sha": "c" * 40}}
            ),
        } | (answers or {})

    def sent(self, method: str, path: str) -> list[dict[str, Any]]:
        """The data of each request that changed something."""
        return [
            json.loads(request.content)
            for request in self.requests
            if (request.method, request.url.path) == (method, path)
        ]

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answers[request.url.raw_path.decode()]
