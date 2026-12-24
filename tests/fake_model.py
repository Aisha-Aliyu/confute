"""Stands in for the model. It answers from a script, so no test costs money."""

import json
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

type Block = dict[str, Any]


def say(text: str) -> Block:
    return {"type": "text", "text": text}


def use(tool: str, **arguments: object) -> Block:
    return {"type": "tool_use", "name": f"mcp__confute__{tool}", "input": arguments}


class FakeModel(ThreadingHTTPServer):
    """Speaks as much of the Messages API as one review needs."""

    def __init__(self, script: Iterable[Block | int], tokens: int = 100) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.script = list(script)  # a number stands for that HTTP error
        self.tokens = tokens
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.url = f"http://127.0.0.1:{self.server_port}"

    def text(self) -> str:
        """Everything the model was told."""
        return json.dumps(self.requests[-1], ensure_ascii=False)


class _Handler(BaseHTTPRequestHandler):
    server: FakeModel

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests.append(json.loads(body))
        self.server.headers.append(dict(self.headers))
        step = self.server.script.pop(0) if self.server.script else say("Done.")
        if isinstance(step, int):
            message = {"type": "api_error", "message": "Not today."}
            self._begin(step, "application/json")
            self.wfile.write(json.dumps({"type": "error", "error": message}).encode())
            return
        self._begin(200, "text/event-stream")
        usage = {"input_tokens": self.server.tokens, "output_tokens": 1}
        empty = {"id": "msg_1", "type": "message", "role": "assistant", "model": "m"}
        self._send("message_start", message=empty | {"content": [], "usage": usage})
        if step["type"] == "text":
            start, delta = say(""), {"type": "text_delta", "text": step["text"]}
        else:
            start = step | {"input": {}, "id": f"toolu_{len(self.server.requests)}"}
            words = json.dumps(step["input"])
            delta = {"type": "input_json_delta", "partial_json": words}
        self._send("content_block_start", index=0, content_block=start)
        self._send("content_block_delta", index=0, delta=delta)
        self._send("content_block_stop", index=0)
        reason = "end_turn" if step["type"] == "text" else "tool_use"
        self._send("message_delta", delta={"stop_reason": reason}, usage=usage)
        self._send("message_stop")

    def _begin(self, status: int, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.end_headers()

    def _send(self, kind: str, **data: object) -> None:
        event = json.dumps({"type": kind} | data)
        self.wfile.write(f"event: {kind}\ndata: {event}\n\n".encode())

    def log_message(self, format: str, *args: object) -> None:
        pass
