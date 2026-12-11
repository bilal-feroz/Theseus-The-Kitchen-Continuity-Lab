"""Evidence for openminion#1081: which temperature reaches the provider, case by case.

Every request goes to a local fake server that answers in Ollama's or Anthropic's format; no model, real key or
network. Each case runs twice: unchanged ("dev") and with the one-line proposal from the issue patched into this
process ("one-line"). Measured on openminion dev 04956e1e.

usage: python temperature_1081.py [out.json]
"""

import contextlib
import http.server
import json
import logging
import os
import pathlib
import subprocess
import sys
import tempfile
import threading

ABSENT = "absent"
seen: list = []


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path.endswith("/api/chat"):
            seen.append(body.get("options", {}).get("temperature", ABSENT))
            reply = {"model": "m", "created_at": "2026-01-01T00:00:00Z", "done": True,
                     "done_reason": "stop", "message": {"role": "assistant", "content": "Hi."}}
        else:
            seen.append(body.get("temperature", ABSENT))
            reply = {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"),
                     "content": [{"type": "text", "text": "Hi."}], "stop_reason": "end_turn",
                     "usage": {"input_tokens": 1, "output_tokens": 1}}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_address[1]}"
CLI = pathlib.Path(sys.executable).with_name("openminion")
os.environ["ANTHROPIC_API_KEY"] = "local-fake-not-a-key"

from openminion import Agent, APIRuntime  # noqa: E402
from openminion.base.config.io import load_config  # noqa: E402
from openminion.modules.llm.providers import factory  # noqa: E402
from openminion.modules.llm.schemas import LLMRequest  # noqa: E402

_original = factory._runtime_llmctl_config


def _one_line(**kwargs):
    config = _original(**kwargs)
    config["llmctl"]["generation_defaults"] = {"temperature": kwargs["provider_payload"].get("temperature")}
    return config


@contextlib.contextmanager
def mode(name):
    factory._runtime_llmctl_config = _one_line if name == "one-line" else _original
    try:
        yield
    finally:
        factory._runtime_llmctl_config = _original


def home(provider, edit):
    root = pathlib.Path(tempfile.mkdtemp())
    subprocess.run([str(CLI), "--home-root", str(root), "config", "init", "--provider", provider, "--force"],
                   check=True, capture_output=True)
    path = root / ".openminion" / "agents.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    block = config["providers"][provider]
    block["base_url"] = BASE + ("/v1" if provider == "anthropic" else "")
    edit(config, block)
    path.write_text(json.dumps(config), encoding="utf-8")
    return root, path


def agent_turn(provider, edit):
    root, path = home(provider, edit)
    seen.clear()
    runtime = APIRuntime.from_config_path(str(path), home_root=str(root), data_root=str(root / ".openminion"))
    try:
        with Agent(runtime=runtime, instructions="You are helpful.", session_id="s") as agent:
            result = agent.run("Hello")
        error = getattr(result, "error", None) or ""
    except Exception as exc:  # the run itself raised
        error = f"raised {type(exc).__name__}: {exc}"
    finally:
        runtime.close()
    parsed = load_config(str(path)).providers.__dict__[provider].temperature
    return parsed, list(seen), str(error)[:160]


def client_calls(edit):
    root, path = home("ollama", edit)
    handle = factory.build_runtime_llm_handle(load_config(str(path)), logging.getLogger("t04"))
    hello = [{"role": "user", "content": "Hello"}]
    out = {}
    try:
        for label, call in [
            ("complete()", lambda: handle.client.complete(hello)),
            ("complete(temperature=0.4)", lambda: handle.client.complete(hello, temperature=0.4)),
            ("complete(temperature=0.0)", lambda: handle.client.complete(hello, temperature=0.0)),
            ("call(LLMRequest(temperature=0.4))",
             lambda: handle.client.call_sync(LLMRequest.model_validate({"messages": hello, "temperature": 0.4}))),
            ("stream()", lambda: list(handle.client.stream(hello))),
            ("stream(temperature=0.4)", lambda: list(handle.client.stream(hello, temperature=0.4))),
        ]:
            seen.clear()
            call()
            out[label] = list(seen)
    finally:
        handle.close()
    return out


def drop(key):
    return lambda config, block: block.pop(key)


def setv(key, value):
    return lambda config, block: block.__setitem__(key, value)


def agent_override(value):
    def edit(config, block):
        block["temperature"] = 0.9
        config["agents"]["openminion"]["provider_config_overrides"] = {"temperature": value}
    return edit


CASES = [
    ("ollama: temperature omitted", "ollama", drop("temperature")),
    ("ollama: temperature null", "ollama", setv("temperature", None)),
    ("ollama: temperature 0.0", "ollama", setv("temperature", 0.0)),
    ("ollama: temperature 0.9", "ollama", setv("temperature", 0.9)),
    ("ollama: provider 0.9, agent provider_config_overrides 0.5", "ollama", agent_override(0.5)),
    ("anthropic: config init as written (claude-sonnet-5, 0.2)", "anthropic", lambda c, b: None),
    ("anthropic: claude-haiku-4-5, 0.9", "anthropic", lambda c, b: b.update(model="claude-haiku-4-5", temperature=0.9)),
]

report = {"agent_turns": [], "llm_client": {}}
for label, provider, edit in CASES:
    row = {"case": label}
    for name in ("dev", "one-line"):
        with mode(name):
            parsed, sent, error = agent_turn(provider, edit)
        row["parsed"] = parsed
        row[name] = {"sent": sent, "error": error}
    report["agent_turns"].append(row)
    print(json.dumps(row))

for name in ("dev", "one-line"):
    with mode(name):
        report["llm_client"][name] = client_calls(setv("temperature", 0.9))
    print(name, json.dumps(report["llm_client"][name]))

import openminion  # noqa: E402

report["openminion"] = getattr(openminion, "__version__", "?")
pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "temperature_1081.json").write_text(json.dumps(report, indent=1))
server.shutdown()
