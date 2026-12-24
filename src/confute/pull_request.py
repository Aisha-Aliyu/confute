import re
from dataclasses import dataclass
from typing import Self

# These end up in API paths, so only plain ASCII names get through.
# Whether the repository exists is GitHub's call, not ours.
_OWNER = r"(?P<owner>[\w-]{1,39})"
_REPO = r"(?P<repo>[\w.-]{1,100})"
_NUMBER = r"(?P<number>[1-9]\d{0,8})"

_LINK = re.compile(
    rf"https://github\.com/{_OWNER}/{_REPO}/pull/{_NUMBER}(?:[/?#].*)?", re.ASCII
)
_SHORT = re.compile(rf"{_OWNER}/{_REPO}#{_NUMBER}", re.ASCII)


@dataclass(frozen=True, slots=True)
class PullRequestRef:
    owner: str
    repo: str
    number: int

    @classmethod
    def parse(cls, text: str) -> Self:
        text = text.strip()
        match = _LINK.fullmatch(text) or _SHORT.fullmatch(text)
        if match is None or match["repo"] in {".", ".."}:
            raise ValueError(
                "expected https://github.com/OWNER/REPO/pull/NUMBER"
                " or OWNER/REPO#NUMBER"
            )
        return cls(match["owner"], match["repo"], int(match["number"]))

    def __str__(self) -> str:
        return f"{self.owner}/{self.repo}#{self.number}"
