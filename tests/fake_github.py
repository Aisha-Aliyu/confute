"""Stands in for api.github.com, so no test needs the network."""

from typing import Any

import httpx

PULL_PATH = "/repos/amina/shop/pulls/7"
FILES_PATH = f"{PULL_PATH}/files?per_page=100"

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
    },
    {
        "filename": "tests/test_totals.py",
        "status": "added",
        "additions": 10,
        "deletions": 0,
    },
]


def compare_path(base: str, head: str) -> str:
    return f"/repos/amina/shop/compare/{base}...{head}?per_page=1"


class FakeGitHub(httpx.MockTransport):
    def __init__(self, answers: dict[str, httpx.Response] | None = None) -> None:
        super().__init__(self._answer)
        self.requests: list[httpx.Request] = []
        self.answers = {
            PULL_PATH: httpx.Response(200, json=PULL),
            FILES_PATH: httpx.Response(200, json=FILES),
            compare_path("a" * 40, "b" * 40): httpx.Response(
                200, json={"merge_base_commit": {"sha": "c" * 40}}
            ),
        } | (answers or {})

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answers[request.url.raw_path.decode()]
