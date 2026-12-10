"""The orchestrator's side of a worker process."""

from __future__ import annotations

import json
import queue
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from theseus.runtime import envs

WORKER = Path(__file__).with_name("worker.py")


class WorkerFailure(Exception):
    """The SDK or its process failed. `type` is the original exception type."""

    def __init__(self, during: str, type_: str, message: str, bases: list[str] | None = None):
        super().__init__(f"{type_} during {during}: {message}")
        self.during, self.type, self.message, self.bases = during, type_, message, bases or []


class Worker:
    def __init__(self, version: str, home: Path, world: Path, arm: str, *, log: Path, key_env: str = "",
                 synthetic_double_call: str = "", on_message: Callable[[dict], None] = lambda message: None):
        envs.require(version)
        self.version, self.home, self.world, self.arm = version, home, world, arm
        self.on_message = on_message
        self._synthetic = synthetic_double_call
        self._replies: queue.Queue[dict] = queue.Queue()
        log.parent.mkdir(parents=True, exist_ok=True)
        self._log = log.open("ab")
        # -P keeps this project's directory off the import path of the isolated environment.
        self.process = subprocess.Popen(
            [envs.python(version), "-P", "-u", WORKER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self._log, text=True, encoding="utf-8", cwd=home,
            env=envs.worker_environment(home, key_env=key_env))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            message = json.loads(line)
            if message["kind"] in ("opened", "turn_result", "closed", "error"):
                self._replies.put(message)
            else:
                self.on_message(message)
        self._replies.put({"kind": "exit", "code": self.process.wait()})

    def _send(self, cmd: str, **data) -> None:
        try:
            self.process.stdin.write(json.dumps({"cmd": cmd, **data}) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError) as error:
            raise WorkerFailure(cmd, "WorkerExited", "the worker process is gone") from error

    def _reply(self, wanted: str, during: str, timeout: float) -> dict:
        try:
            message = self._replies.get(timeout=timeout)
        except queue.Empty:
            self.kill()
            raise WorkerFailure(during, "WorkerTimeout", f"no answer within {timeout:.0f} s") from None
        if message["kind"] == wanted:
            return message
        if message["kind"] == "error":
            raise WorkerFailure(during, message["type"], message["message"], message["bases"])
        raise WorkerFailure(during, "WorkerExited", f"the worker stopped with exit code {message.get('code')}")

    def open(self, timeout: float = 180) -> dict:
        self._send("open", home=str(self.home), world=str(self.world), arm=self.arm,
                   synthetic_double_call=self._synthetic)
        opened = self._reply("opened", "open", timeout)
        if (found := opened["versions"]["openminion"]) != self.version:
            self.kill()
            raise WorkerFailure("open", "WrongVersion", f"asked for {self.version}, got {found}")
        return opened

    def turn(self, *, timeout: float, **command) -> dict:
        self._send("turn", timeout=timeout, **command)
        return self._reply("turn_result", f"turn {command['turn']}", timeout + 60)

    def approve(self, approval_id: str, allow: bool) -> None:
        self._send("approval", approval_id=approval_id, allow=allow)

    def close(self, timeout: float = 60) -> None:
        """Close the runtime and wait for the process, so no writer is left behind."""
        if self.process.poll() is None:
            self._send("close")
            self._reply("closed", "close", timeout)
            try:
                self.process.wait(timeout)
            except subprocess.TimeoutExpired:
                self.kill()
        self._log.close()

    def kill(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(10)
        self._log.close()
