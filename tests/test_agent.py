import asyncio
import json
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from threading import Thread

import pytest
from fake_model import Block, FakeModel, say, use

from confute.agent import AgentError, Investigation, investigate
from confute.checkout import Checkout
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
) -> tuple[Investigation, FakeModel]:
    with FakeModel(script, tokens) as model:
        Thread(target=model.serve_forever, daemon=True).start()
        monkeypatch.setenv("ANTHROPIC_BASE_URL", model.url)
        try:
            return asyncio.run(investigate(brief, tools, "claude-opus-5-6", 1.0)), model
        finally:
            model.shutdown()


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

    names = {tool["name"] for tool in model.requests[0]["tools"]}
    assert {name for name in names if name.startswith("mcp__confute__")} == {
        "mcp__confute__read_code",
        "mcp__confute__search_code",
        "mcp__confute__prove",
    }
    assert "No such tool available: Bash" in model.text()


@pytest.mark.skipif(not Path("/proc/self/environ").exists(), reason="needs Linux")
def test_the_agent_does_not_have_the_github_token(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    environments: list[bytes] = []

    def look_around(test: str, prediction: str) -> Proof:
        for file in Path("/proc").glob("[0-9]*/environ"):
            with suppress(OSError):  # processes of others, or gone by now
                environments.append(file.read_bytes())
        return PROVEN

    desk = Tools(code, look_around, lambda text: None)
    run([use("prove", **CLAIM), say("Done.")], desk, monkeypatch)

    ours = b"CLAUDE_AGENT_SDK_CLIENT_APP=confute/"
    (agent,) = [text for text in environments if ours in text]
    assert b"secret" not in agent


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


def test_says_why_the_model_did_not_answer(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("confute.agent.RETRIES", 0)

    with pytest.raises(AgentError, match="Invalid API key"):
        run([401], tools(code), monkeypatch)


def test_asks_for_a_key_when_there_is_none(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    with pytest.raises(AgentError, match="needs ANTHROPIC_API_KEY"):
        run([], tools(code), monkeypatch)


def test_stops_when_the_budget_is_used_up(
    code: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tools(code)
    script = [use("prove", **CLAIM), use("read_code", path="shop.py"), say("Done.")]

    result, _ = run(script, desk, monkeypatch, tokens=200_000)

    assert result.stopped == "The budget ran out."
    assert len(desk.findings) == 1
