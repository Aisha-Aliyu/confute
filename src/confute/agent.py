import asyncio
import os
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ClaudeSDKError,
    ResultMessage,
    SdkMcpTool,
    SystemMessage,
    create_sdk_mcp_server,
)
from pydantic import BaseModel

from confute.errors import ReadableError
from confute.sandbox import SandboxError
from confute.tools import Claim, Read, Search, Tools

MOST_STEPS = 40
LONGEST = 20 * 60  # seconds
RETRIES = 7  # about a minute, so that a limit per minute is over by then

_INSTRUCTIONS = Path(__file__).with_name("instructions.md")


class AgentError(ReadableError): ...


@dataclass(frozen=True, slots=True)
class Investigation:
    """How the work of the agent went. What it proved is in its tools."""

    cost: float | None = None  # in dollars, None if nobody knows
    steps: int | None = None
    tokens: int | None = None
    stopped: str = ""  # why it ended early, empty if it did not
    broke: bool = False  # it ended because of an error, and not because of a limit


async def investigate(
    brief: str, tools: Tools, model: str, budget: float
) -> Investigation:
    broken: list[SandboxError] = []
    log: list[str] = []

    def offer[Input: BaseModel](
        name: str, shape: type[Input], use: Callable[[Input], str]
    ) -> SdkMcpTool[Any]:
        async def handle(arguments: dict[str, Any]) -> dict[str, Any]:
            try:
                text = await asyncio.to_thread(use, shape.model_validate(arguments))
            except SandboxError as error:
                broken.append(error)
                raise
            # The model gets to read any other error too, and can try again.
            return {"content": [{"type": "text", "text": text}]}

        schema = shape.model_json_schema()
        return SdkMcpTool(name, schema["description"], schema, handle)

    offered = [
        offer("read_code", Read, tools.read_code),
        offer("search_code", Search, tools.search_code),
        offer("prove", Claim, tools.prove),
    ]
    with TemporaryDirectory(prefix="confute-") as empty:
        options = ClaudeAgentOptions(
            system_prompt=_INSTRUCTIONS.read_text("utf-8"),
            model=model,
            max_budget_usd=budget,
            max_turns=MOST_STEPS,
            # Our three tools and none of the built-in ones, so no shell, no web and
            # no way to write a file.
            tools=[],
            mcp_servers={"confute": create_sdk_mcp_server("confute", tools=offered)},
            allowed_tools=[f"mcp__confute__{tool.name}" for tool in offered],
            # Settings can run commands, and a Claude account can have connectors to
            # mail and files. The agent starts in an empty folder and loads none.
            cwd=empty,
            setting_sources=[],
            strict_mcp_config=True,
            # Or "@/etc/passwd" in a description would bring in that file.
            verbatim_prompts=True,
            env={
                "GITHUB_TOKEN": "",
                "CLAUDE_AGENT_SDK_CLIENT_APP": f"confute/{version('confute')}",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",  # no telemetry
                "CLAUDE_CODE_MAX_RETRIES": str(RETRIES),
            }
            | _other_company(),
            extra_args={"no-session-persistence": None},
            stderr=log.append,
        )
        try:
            async with asyncio.timeout(LONGEST), ClaudeSDKClient(options) as client:
                await client.query(brief)
                async for message in client.receive_response():
                    if broken:
                        raise broken[0]
                    if isinstance(message, SystemMessage):
                        _explain_wait(message, tools.tell)
                    if isinstance(message, ResultMessage):
                        return _sum_up(message)
        except TimeoutError:
            minutes = LONGEST // 60
            return Investigation(stopped=f"It took longer than {minutes} minutes.")
        except ClaudeSDKError as error:
            # The SDK also logs notes, like "[claude-code:unrecognized_model] ...".
            said = [line for line in log if not line.startswith("[claude-code:")]
            reason = said[-1] if said else str(error).partition("\n")[0]
            raise AgentError(f"The agent stopped: {reason}") from error
    raise AgentError("The agent stopped without an answer.")


def _other_company() -> dict[str, str]:
    """Settings for a model that is not from Anthropic, if there is one."""
    address = os.environ.get("ANTHROPIC_BASE_URL", "")
    key = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
    if bool(address) != bool(key):
        raise AgentError(
            "ANTHROPIC_BASE_URL and ANTHROPIC_AUTH_TOKEN belong together: the address"
            " of another provider and the key for it."
        )
    if not address:
        return {}
    url = urlsplit(address)
    if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise AgentError(
            "ANTHROPIC_BASE_URL has to start with https://, or others could read the"
            " key on its way."
        )
    # A key for Claude must not end up at that company.
    return {"ANTHROPIC_API_KEY": "", "CLAUDE_CODE_OAUTH_TOKEN": ""}


def _explain_wait(message: SystemMessage, tell: Callable[[str], None]) -> None:
    if message.subtype != "api_retry":
        return
    if message.data.get("error_status") == 401:
        raise AgentError("The model's provider doesn't accept the key.")
    seconds = message.data.get("retry_delay_ms", 0) / 1000
    reason = message.data.get("error", "unknown")
    tell(f"no answer from the model ({reason}), next try in {seconds:.0f} s")


def _sum_up(result: ResultMessage) -> Investigation:
    usage = list((result.model_usage or {}).values())
    # The SDK guesses the price of a model from another provider, and of one that is
    # newer than itself.
    guessed = any(dict(each).get("costBasis") == "unknown" for each in usage)
    budget = "The budget ran out."
    if guessed:
        budget += " The price of this model is unknown, so that is a guess."
    stopped = {
        "error_max_budget_usd": budget,
        "error_max_turns": f"It took more than {MOST_STEPS} steps.",
    }.get(result.subtype, "")
    if result.is_error and not stopped:
        reason = result.result or " ".join(result.errors or ()) or result.subtype
        if "/login" in reason:
            raise AgentError(
                "Confute needs a key to call the model. The file .env.example lists"
                " the kinds it takes."
            )
        raise AgentError(f"The agent stopped: {reason}")
    cost = None if guessed else result.total_cost_usd
    tokens = sum(
        each["inputTokens"]
        + each["cacheReadInputTokens"]
        + each["cacheCreationInputTokens"]
        + each["outputTokens"]
        for each in usage
    )
    return Investigation(cost, result.num_turns, tokens, stopped)
