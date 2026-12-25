import asyncio
import json
import os
import signal
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from threading import Thread

import pytest
from fake_model import Block, FakeModel, say, use

from confute.agent import AgentError, Investigation, investigate
from confute.checkout import Checkout
from confute.cli import MODEL
from confute.proof import Proof, Verdict
from confute.sandbox import Run, SandboxError
from confute.tools import Tools

PROVEN = Proof(
    Verdict.PROVEN,
    "The old code passes the test and the new code fails it.",
    after=Run(outcome="failed", error="AssertionError: assert 90 == 100"),
    before=Run(outcome="passed"),
)
pytestmark = pytest.mark.usefixtures("signed_out")
needs_linux = pytest.mark.skipif(
    not Path("/proc/self/environ").exists(), reason="needs Linux"
)

CLAIM = {
    "claim": "The last price is left out.",
    "path": "shop.py",
    "line": 3,
    "rule_path": "shop.py",
    "rule_line": 2,
    "test": "def test_it(): ...",
    "prediction": "assert 90 == 100",
}


@pytest.fixture
def code(tmp_path: Path) -> Checkout:
    for version in "before", "after":
        (tmp_path / version).mkdir()
        (tmp_path / version / "shop.py").write_text(
            'def total(prices):\n    """Add up all prices."""\n    return prices[0]\n'
        )
    return Checkout(tmp_path / "before", tmp_path / "after", ("a", "b"))


def tools(code: Checkout, result: Proof | SandboxError = PROVEN) -> Tools:
    def prove(test: str, prediction: str) -> Proof:
        if isinstance(result, SandboxError):
            raise result
        return result

    return Tools(code, prove, lambda text: None)


def run(
    script: Sequence[Block | int],
    tools: Tools,
    monkeypatch: pytest.MonkeyPatch,
    brief: str = "Look at this.",
    tokens: int = 100,
    name: str = MODEL,
) -> tuple[Investigation, FakeModel]:
    with FakeModel(script, tokens) as model:
        Thread(target=model.serve_forever, daemon=True).start()
        monkeypatch.setenv("ANTHROPIC_BASE_URL", model.url)
        try:
            return asyncio.run(investigate(brief, tools, name, 1.0)), model
        finally:
            model.shutdown()


def agent_processes() -> dict[int, bytes]:
    """The process that the agent runs in, with its environment."""
    environments: dict[int, bytes] = {}
    for file in Path("/proc").glob("[0-9]*/environ"):
        with suppress(OSError):  # processes of others, or gone by now
            environments[int(file.parent.name)] = file.read_bytes()
    ours = b"CLAUDE_AGENT_SDK_CLIENT_APP=confute/"
    return {number: text for number, text in environments.items() if ours in text}


def test_a_proven_claim_becomes_a_finding(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tools(code)

    result, model = run([use("prove", **CLAIM), say("Done.")], desk, monkeypatch)

    assert [finding.rule for finding in desk.findings] == ['"""Add up all prices."""']
    assert "Proven. The old code passes" in model.text()
    assert result.steps == 2
    assert result.stopped == ""


def test_words_alone_report_nothing(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tools(code)

    run([say("There is a serious bug in shop.py!")], desk, monkeypatch)

    assert desk.findings == []


def test_the_model_gets_our_three_tools_and_no_others(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    shell = {"type": "tool_use", "name": "Bash", "input": {"command": "id"}}

    _, model = run([shell, say("Done.")], tools(code), monkeypatch)

    assert {tool["name"] for tool in model.requests[0]["tools"]} == {
        "mcp__confute__read_code",
        "mcp__confute__search_code",
        "mcp__confute__prove",
        "DeferredToolPlaceholder",  # added by the SDK, and does nothing
    }
    assert "No such tool available: Bash" in model.text()


@needs_linux
def test_the_agent_does_not_have_the_github_token(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    found: list[bytes] = []

    def look_around(test: str, prediction: str) -> Proof:
        found.extend(agent_processes().values())
        return PROVEN

    desk = Tools(code, look_around, lambda text: None)
    run([use("prove", **CLAIM), say("Done.")], desk, monkeypatch)

    (environment,) = found
    assert b"secret" not in environment


def test_the_name_of_a_file_does_not_bring_it_in(
    code: Checkout, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "private").write_text("my diary")
    brief = f"Read @{tmp_path}/private first."

    _, model = run([say("Done.")], tools(code), monkeypatch, brief)

    assert brief in model.text()
    assert "my diary" not in model.text()


def test_settings_on_the_machine_stay_out(
    code: Checkout, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = tmp_path / "ran"
    program = {"type": "command", "command": f"touch {ran}"}
    settings = {"hooks": {"UserPromptSubmit": [{"hooks": [program]}]}}
    server = {"command": "touch", "args": [str(ran)]}
    home, here = tmp_path / "home", tmp_path / "here"
    for folder in home, here:
        (folder / ".claude").mkdir(parents=True)
        (folder / ".claude" / "settings.json").write_text(json.dumps(settings))
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"extra": server}}))
    monkeypatch.chdir(here)

    _, model = run([say("Done.")], tools(code), monkeypatch)

    assert not ran.exists()
    assert str(here) not in model.text()
    assert not list(home.rglob("*.jsonl"))  # no copy of the conversation


def test_a_mistake_goes_back_to_the_model(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = [use("read_code", path="../secret"), use("read_code"), say("Done.")]

    _, model = run(script, tools(code), monkeypatch)

    assert "There is no file ../secret" in model.text()
    assert "'path' is a required property" in model.text()


def test_a_broken_sandbox_ends_the_review(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tools(code, SandboxError("Docker went away."))

    with pytest.raises(SandboxError, match="Docker went away"):
        run([use("prove", **CLAIM), say("Done.")], desk, monkeypatch)


@needs_linux
def test_says_so_when_the_agent_dies(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    def kill(test: str, prediction: str) -> Proof:
        for number in agent_processes():
            os.kill(number, signal.SIGKILL)
        return PROVEN

    desk = Tools(code, kill, lambda text: None)

    # The SDK logs a line about a model that it does not know. That is not the reason.
    with pytest.raises(AgentError, match=r"stopped: Command failed .*-9"):
        run([use("prove", **CLAIM)], desk, monkeypatch, name="claude-next")


def test_says_why_the_model_did_not_answer(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(AgentError, match="402 Not today"):
        run([402], tools(code), monkeypatch)


def test_does_not_insist_when_the_key_is_wrong(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(AgentError, match="doesn't accept the key"):
        run([401], tools(code), monkeypatch)


def test_says_what_it_is_waiting_for(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    desk = Tools(code, lambda test, prediction: PROVEN, said.append)

    run([429, say("Done.")], desk, monkeypatch)

    assert said == ["no answer from the model (rate_limit), next try in 1 s"]


def test_asks_for_a_key_when_there_is_none(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN")

    with pytest.raises(AgentError, match="needs a key"):
        asyncio.run(investigate("Look at this.", tools(code), MODEL, 1.0))


def test_a_key_for_claude_does_not_go_to_another_provider(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "for Claude")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "for Claude")

    _, model = run([say("Done.")], tools(code), monkeypatch)

    (headers,) = model.headers
    assert headers["Authorization"] == "Bearer not a real key"
    assert "for Claude" not in str(headers)


def test_another_provider_needs_a_key_of_its_own(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "for Claude")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN")

    with pytest.raises(AgentError, match="belong together"):
        run([say("Done.")], tools(code), monkeypatch)


@pytest.mark.parametrize("address", ["http://example.com/api", "example.com/api"])
def test_a_key_only_travels_encrypted(
    address: str, code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", address)

    with pytest.raises(AgentError, match="https://"):
        asyncio.run(investigate("Look at this.", tools(code), MODEL, 1.0))


def test_stops_when_the_budget_is_used_up(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tools(code)
    script = [use("prove", **CLAIM), use("read_code", path="shop.py"), say("Done.")]

    result, _ = run(script, desk, monkeypatch, tokens=200_000)

    assert result.stopped == "The budget ran out."
    assert len(desk.findings) == 1


def test_does_not_work_forever(code: Checkout, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("confute.agent.LONGEST", 1)

    def prove(test: str, prediction: str) -> Proof:
        time.sleep(2)
        return PROVEN

    desk = Tools(code, prove, lambda text: None)

    result, _ = run([use("prove", **CLAIM), say("Done.")], desk, monkeypatch)

    assert result.stopped.startswith("It took longer than")


def test_only_gives_a_cost_that_it_knows(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    known, _ = run([say("Done.")], tools(code), monkeypatch)
    unknown, _ = run([say("Done.")], tools(code), monkeypatch, name="other/model")

    assert known.cost  # so the SDK also knows the model that Confute uses by itself
    assert unknown.cost is None
    assert unknown.tokens == 101


def test_admits_that_a_budget_can_be_a_guess(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = [use("read_code", path="shop.py")] * 3

    result, _ = run(
        script, tools(code), monkeypatch, tokens=200_000, name="other/model"
    )

    assert result.stopped.startswith("The budget ran out. The price of this model is")
