"""Shared by the repro scripts. Needs OpenMinion and the standard library, no model, no key, no network.

A local server answers in Ollama's wire format with the replies a script has queued, and keeps every request. What a
script reports is therefore what the runtime really sent, stored or executed.
"""

from __future__ import annotations

import http.server
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

WORK = Path(tempfile.mkdtemp(prefix="openminion-repro-"))
for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):  # nothing may touch the real user profile
    os.environ[name] = str(WORK)
logging.disable(logging.WARNING)

from openminion import APIRuntime, __version__  # noqa: E402

FINAL = '<finalization_status>{"status":"final_answer","reasoning":"script"}</finalization_status>'
BOOKKEEPING = {
    "UserMessageCandidateReport": {"items": []},
    "FinalizationStatus": {"status": "final_answer", "reasoning": "script"},
    "ClosureJudgment": {"satisfied": True, "next_action": "close", "reason": "script"},
    "_ClosureFinalAnswerRepair": {"final_answer": "Done."},
    "FreshnessContract": {"intent": "task", "domain": "kitchen", "time_sensitive": False, "needs_live_data": False,
                          "needs_sources": False, "needs_exact_date": False, "answer_mode": "local_only", "reason": "script",
                          "confidence": 1.0},
}


class Model:
    """Plays the model. `replies` holds texts and (tool, arguments) pairs; `judge` may change structured answers."""

    def __init__(self) -> None:
        self.replies: list = []
        self.requests: list[dict] = []
        self.calls = 0
        self.judge = lambda title, request, answer: answer
        model = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None: ...

            def do_POST(self) -> None:
                request = json.loads(self.rfile.read(int(self.headers["content-length"])))
                body = json.dumps({"model": request["model"], "created_at": "2026-01-01T00:00:00Z", "done": True,
                                   "done_reason": "stop", "message": model.answer(request), "prompt_eval_count": 1,
                                   "eval_count": 1}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_address[1]}"

    def answer(self, request: dict) -> dict:
        schema = request.get("format")
        if isinstance(schema, dict):
            title = schema.get("title", "")
            return {"role": "assistant", "content": json.dumps(self.judge(title, request, dict(BOOKKEEPING.get(title, {}))))}
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else "Done."
        if isinstance(reply, str):
            return {"role": "assistant", "content": reply + FINAL}
        tool, arguments = reply
        self.calls += 1
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": f"call_{self.calls}", "function": {"index": 0, "name": tool, "arguments": arguments}}]}

    def sent(self) -> str:
        """Everything the runtime showed the model in agent requests, as one text."""
        return "\n".join(m.get("content") or "" for r in self.requests for m in r["messages"])


def cli(home: Path, *args: str) -> subprocess.CompletedProcess:
    binary = Path(sys.executable).with_name("openminion.exe" if os.name == "nt" else "openminion")
    return subprocess.run([binary, "--home-root", str(home), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180)


def config_path(home: Path) -> Path:
    return home / ".openminion" / "agents.json"


def new_home(name: str, model: Model, **provider) -> Path:
    """A home made by `openminion config init`. Only the provider's address, model name and tool format are changed."""
    home = WORK / name
    home.mkdir()
    made = cli(home, "config", "init", "--provider", "ollama", "--force")
    assert made.returncode == 0, made.stderr
    config = json.loads(config_path(home).read_text(encoding="utf-8"))
    config["providers"]["ollama"] |= {"base_url": model.url, "model": "script", "tool_call_strategy": "native", **provider}
    config["action_policy"] |= {"mode": "auto", "default_action": "require_confirm",
                                "rules": [{"match": {"tool_name": "memory.write"}, "mode": "auto"}]}
    config_path(home).write_text(json.dumps(config, indent=2), encoding="utf-8")
    return home


def open_runtime(home: Path) -> APIRuntime:
    return APIRuntime.from_config_path(str(config_path(home)), home_root=str(home), data_root=str(home / ".openminion"),
                                       logging_mode="interactive")


def report(finding: str, reproduced: bool, **facts) -> None:
    print(json.dumps({"finding": finding, "openminion": __version__, "reproduced": reproduced, **facts}, ensure_ascii=False))
    sys.stdout.flush()
    os._exit(0)
