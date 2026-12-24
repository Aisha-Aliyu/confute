import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ClaudeSDKError,
    ResultMessage,
    SdkMcpTool,
    create_sdk_mcp_server,
)
from pydantic import BaseModel

from confute.errors import ReadableError
from confute.sandbox import SandboxError
from confute.tools import Claim, Read, Search, Tools

MOST_STEPS = 60
RETRIES = 5  # about 15 seconds. A wrong key is tried again as well.

_INSTRUCTIONS = Path(__file__).with_name("instructions.md")


class AgentError(ReadableError): ...


@dataclass(frozen=True, slots=True)
class Investigation:
    """How the work of the agent went. What it proved is in its tools."""

    cost: float | None = None  # in dollars, None if nobody knows
    steps: int | None = None
    stopped: str = ""  # why it ended early, empty if it did not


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
            },
            extra_args={"no-session-persistence": None},
            stderr=log.append,
        )
        try:
            async with ClaudeSDKClient(options) as client:
                await client.query(brief)
                async for message in client.receive_response():
                    if broken:
                        raise broken[0]
                    if isinstance(message, ResultMessage):
                        return _sum_up(message)
        except ClaudeSDKError as error:
            # The SDK also logs notes, like "[claude-code:unrecognized_model] ...".
            said = [line for line in log if not line.startswith("[claude-code:")]
            reason = said[-1] if said else str(error).partition("\n")[0]
            raise AgentError(f"The agent stopped: {reason}") from error
    raise AgentError("The agent stopped without an answer.")


def _sum_up(result: ResultMessage) -> Investigation:
    stopped = {
        "error_max_budget_usd": "The budget ran out.",
        "error_max_turns": f"It took more than {MOST_STEPS} steps.",
    }.get(result.subtype, "")
    if result.is_error and not stopped:
        reason = result.result or " ".join(result.errors or ()) or result.subtype
        if "/login" in reason:
            raise AgentError(
                "Confute needs ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN to call"
                " Claude. The file .env.example explains both."
            )
        raise AgentError(f"The agent stopped: {reason}")
    # For a model that is newer than the SDK, the cost is a guess.
    guessed = any(
        dict(usage).get("costBasis") == "unknown"
        for usage in (result.model_usage or {}).values()
    )
    cost = None if guessed else result.total_cost_usd
    return Investigation(cost, result.num_turns, stopped)
