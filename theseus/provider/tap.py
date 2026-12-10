"""A transparent recorder between one runtime and its model provider.

Every arm has its own tap. In live mode it forwards each request unchanged and
returns the provider's answer unchanged. In scripted mode the same endpoint is
answered by the deterministic policy in `scripted.py`.

The recording shows what the resumed runtime actually put in front of the
model. That separates "the runtime lost the context" from "the model had the
context and ignored it", which chat output alone cannot do.

Two records are kept. `exchanges` is the small projection that goes into the
evidence bundle: counts, tool names and marker hits, no prompt text and no
headers. The full bodies go to a local log that is never exported.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

FORWARDED_HEADERS = ("content-type", "accept", "authorization", "x-api-key", "http-referer", "x-title")
# One model request at a time: local models share one GPU, and shared public endpoints are not ours to flood.
_live_gate = threading.Semaphore(1)


class Tap:
    def __init__(self, *, upstream: str = "", responder: Callable[[dict], dict] | None = None, log: Path | None = None,
                 on_exchange: Callable[[dict], None] = lambda exchange: None):
        self.upstream, self.responder, self.log, self.on_exchange = upstream, responder, log, on_exchange
        self.exchanges: list[dict] = []
        self.markers: dict[str, str] = {}
        self.turn = ""
        self._lock = threading.Lock()
        tap = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:
                tap._handle(self, None)

            def do_POST(self) -> None:
                tap._handle(self, self.rfile.read(int(self.headers.get("content-length", 0))))

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        # The upstream path is kept, because some providers are configured with a full endpoint.
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}{urlsplit(upstream).path}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # ------------------------------------------------------------ handling

    def _handle(self, handler: BaseHTTPRequestHandler, body: bytes | None) -> None:
        started = time.monotonic()
        request = _json(body)
        if self.responder is not None:
            status, kind = 200, "application/json"
            answer = json.dumps(self.responder(request) if request else {"models": []}).encode()
        else:
            status, kind, answer = self._forward(handler, body)
        if request is not None:
            self._record(request, _json(answer), status, time.monotonic() - started)
        try:
            handler.send_response(status)
            handler.send_header("content-type", kind)
            handler.send_header("content-length", str(len(answer)))
            handler.end_headers()
            handler.wfile.write(answer)
        except OSError:
            pass  # the runtime gave up waiting; the exchange is recorded either way

    def _forward(self, handler: BaseHTTPRequestHandler, body: bytes | None) -> tuple[int, str, bytes]:
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(self.upstream))
        headers = {k: v for k, v in handler.headers.items() if k.lower() in FORWARDED_HEADERS}
        request = urllib.request.Request(origin + handler.path, data=body, headers=headers, method=handler.command)
        with _live_gate:
            try:
                with urllib.request.urlopen(request, timeout=600) as response:
                    return response.status, response.headers.get("content-type", "application/json"), response.read()
            except urllib.error.HTTPError as error:
                return error.code, error.headers.get("content-type", "application/json"), error.read()
            except OSError as error:
                return 502, "application/json", json.dumps({"error": f"provider unreachable: {error}"}).encode()

    def _record(self, request: dict, answer, status: int, seconds: float) -> None:
        messages = request.get("messages") or []
        schema = request.get("format")
        exchange = {
            "turn": self.turn,
            # Structured requests are the runtime's own bookkeeping calls, not agent turns.
            "purpose": (schema.get("title") or "structured") if isinstance(schema, dict) else "agent",
            "status": status, "seconds": round(seconds, 2), "model": request.get("model"),
            "sampling_sent": sorted(k for k in ("options", "temperature", "seed", "top_p") if request.get(k) is not None),
            "messages": len(messages), "characters": len(json.dumps(request)),
            "tools_offered": [t.get("function", {}).get("name") for t in request.get("tools") or []],
            "markers": self.marker_hits(messages),
            "tool_calls": [{"tool": name, "args": args} for name, args in tool_calls(answer)],
        }
        with self._lock:
            exchange["n"] = len(self.exchanges) + 1
            self.exchanges.append(exchange)
            if self.log is not None:
                with self.log.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({**exchange, "request": request, "response": answer}) + "\n")
        self.on_exchange(exchange)

    def marker_hits(self, messages: list[dict]) -> dict[str, int]:
        """How often each scenario marker occurs outside the newest user message."""
        newest = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
        earlier = "\n".join(text_of(m) for i, m in enumerate(messages) if i != newest)
        return {name: len(re.findall(pattern, earlier, re.IGNORECASE)) for name, pattern in self.markers.items()}


def text_of(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return "\n".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def tool_calls(answer) -> list[tuple[str, dict]]:
    """Tool calls in an Ollama or an OpenAI-style answer. `task_update` is runtime protocol, not a tool argument."""
    if not isinstance(answer, dict):
        return []
    message = answer.get("message") or ((answer.get("choices") or [{}])[0] or {}).get("message") or {}
    found = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        args = function.get("arguments")
        if isinstance(args, str):
            args = _json(args.encode()) or {}
        if isinstance(args, dict):
            args = {k: v for k, v in args.items() if k != "task_update"}
        found.append((function.get("name", ""), args))
    return found


def _json(body: bytes | None):
    try:
        return json.loads(body) if body else None
    except ValueError:
        return None
