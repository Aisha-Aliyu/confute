"""Reviews the pull requests in cases.toml and writes down what came out.

    uv run python benchmark/measure.py results.json --model MODEL

A pull request that already has a result is skipped. When the free requests of a
provider are used up, start it again the next day. The order is random, so one that
needs all the requests of a day can't keep the others from their turn.
"""

import argparse
import os
import random
import sys
import time
import tomllib
from collections.abc import Iterator, Sequence
from pathlib import Path

import httpx
from pydantic import BaseModel, TypeAdapter

from confute.agent import AgentError
from confute.checkout import check_out
from confute.errors import ReadableError
from confute.github import GitHub
from confute.proof import Verdict, still_fails
from confute.pull_request import PullRequestRef
from confute.review import review
from confute.sandbox import Sandbox
from confute.tools import Claim

CASES = Path(__file__).with_name("cases.toml")
BUDGET = 10.0  # high, because the SDK guesses the price of a free model


class Case(BaseModel):
    pull: str
    broke: str = ""  # empty if nobody had to repair it since
    repaired_in: str = ""
    # What I think of anything else that Confute reported, once I have read it.
    new_bug: str = ""
    false_alarm: str = ""


class Proven(BaseModel):
    claim: Claim
    # Whether its test passes on the repaired code, so that it is the known bug. None
    # if the test gave no clear answer there.
    repaired: bool | None


class Result(BaseModel):
    pull: str
    model: str
    proven: list[Proven]
    tried: list[Verdict]
    minutes: float
    steps: int | None
    tokens: int | None
    cost: float | None
    stopped: str
    log: list[str]


_results = TypeAdapter(list[Result])


def main(
    argv: Sequence[str] | None = None, transport: httpx.BaseTransport | None = None
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("results", type=Path, help="a JSON file, made if missing")
    parser.add_argument("--model", required=True)
    arguments = parser.parse_args(argv)

    cases = read_cases()
    file: Path = arguments.results
    results = _results.validate_json(file.read_bytes()) if file.exists() else []
    known = {result.pull for result in results if result.model == arguments.model}
    failed: list[str] = []
    in_a_row = 0
    with GitHub(os.environ.get("GITHUB_TOKEN", ""), transport) as github:
        for case in random.sample(cases, len(cases)):
            if case.pull in known:
                continue
            _tell(case.pull)
            try:
                results.append(measure(github, case, arguments.model))
            except ReadableError as error:
                failed.append(f"No result for `{case.pull}`: {error}")
                _tell(failed[-1])
                in_a_row += 1
                if in_a_row == 2:  # most likely today's free requests are used up
                    break
            else:
                in_a_row = 0
                _save(results, file)
    ours = [result for result in results if result.model == arguments.model]
    print("\n\n".join(["\n".join(table(cases, ours)), *failed]))
    return 0


def _save(results: list[Result], file: Path) -> None:
    """Replace the file at once, so that an interruption can't leave half of it."""
    unfinished = file.with_suffix(".unfinished")
    unfinished.write_bytes(_results.dump_json(results, indent=2))
    unfinished.replace(file)


def read_cases() -> list[Case]:
    return TypeAdapter(list[Case]).validate_python(
        tomllib.loads(CASES.read_text())["case"]
    )


def measure(github: GitHub, case: Case, model: str) -> Result:
    ref = PullRequestRef.parse(case.pull)
    pull = github.pull_request(ref)
    log: list[str] = []
    start = time.monotonic()
    with check_out(ref, github.merge_base(ref, pull), pull.head_commit) as code:
        done = review(pull, code, model, BUDGET, log.append)
    minutes = (time.monotonic() - start) / 60
    work = done.investigation
    if work.broke:
        raise AgentError(work.stopped)

    claims = [finding.claim for finding in done.findings]
    repaired: list[bool | None] = [False] * len(claims)
    if claims and case.repaired_in:
        with check_out(ref, case.repaired_in, case.repaired_in) as code:
            run = Sandbox(code.after).run
            fails = [still_fails(claim.test, claim.prediction, run) for claim in claims]
        repaired = [None if answer is None else not answer for answer in fails]
    return Result(
        pull=case.pull,
        model=model,
        proven=[
            Proven(claim=claim, repaired=fixed)
            for claim, fixed in zip(claims, repaired, strict=True)
        ],
        tried=done.verdicts,
        minutes=round(minutes, 1),
        steps=work.steps,
        tokens=work.tokens,
        cost=work.cost,
        stopped=work.stopped,
        log=log,
    )


def table(cases: Sequence[Case], results: Sequence[Result]) -> Iterator[str]:
    by_pull = {result.pull: result for result in results}
    yield "| Pull request | What it broke | Found | Other claims | Minutes |"
    yield "| --- | --- | --- | --- | --- |"
    for case in cases:
        name = f"`{case.pull}`"
        broke = case.broke or "Nothing known"
        if case.pull not in by_pull:
            yield f"| {name} | {broke} | not measured yet | | |"
            continue
        result = by_pull[case.pull]
        found = ("yes" if _found(result) else "no") if case.broke else ""
        if result.stopped:
            found = f"{found} (partial: {result.stopped})".strip()
        others = sum(not claim.repaired for claim in result.proven)
        yield f"| {name} | {broke} | {found} | {others} | {result.minutes} |"
    yield ""
    bugs = [by_pull[c.pull] for c in cases if c.broke and c.pull in by_pull]
    others = sum(not claim.repaired for each in results for claim in each.proven)
    yield (
        f"Found {sum(map(_found, bugs))} of {len(bugs)} known bugs in {len(results)}"
        f" pull requests, and proved {others} other claims."
    )


def _found(result: Result) -> bool:
    return any(claim.repaired for claim in result.proven)


def _tell(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main())
