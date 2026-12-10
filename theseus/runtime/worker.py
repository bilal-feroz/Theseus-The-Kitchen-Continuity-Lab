"""Runs inside an isolated OpenMinion environment and drives the real SDK.

The orchestrator starts one worker per runtime home, sends JSON commands on
stdin and reads JSON messages on stdout. A worker owns the only writer of its
home, so "close the worker" and "close the writers" are the same thing.

    open      build the runtime from the home's own configuration
    turn      one Agent.run on a session, resuming `thread_id` when given
    approval  answer to a pending approval callback
    close     shut the runtime down and exit

Only public OpenMinion imports are used. Nothing here decides what the agent
should do or whether a run succeeded.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import sys
import threading
import traceback
from importlib import metadata
from pathlib import Path

# The kitchen is imported by path: this process must not see the dependencies of
# the orchestrator's environment.
sys.path.append(str(Path(__file__).resolve().parent.parent / "kitchen"))

from world import MUTATIONS, Kitchen, KitchenError  # noqa: E402

PACKAGES = ("openminion", "sophiagraph", "pydantic", "httpx", "sqlalchemy", "alembic")


class Channel:
    """JSON lines on the original stdout. Library prints are sent to stderr."""

    def __init__(self) -> None:
        self._out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
        os.dup2(2, 1)
        self._lock = threading.Lock()
        self.commands: queue.Queue[dict] = queue.Queue()
        self.approvals: queue.Queue[dict] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in sys.stdin:
            message = json.loads(line)
            (self.approvals if message["cmd"] == "approval" else self.commands).put(message)
        os._exit(3)  # the orchestrator went away

    def send(self, kind: str, **data) -> None:
        with self._lock:
            self._out.write(json.dumps({"kind": kind, **data}, default=str) + "\n")


class Worker:
    def __init__(self, channel: Channel) -> None:
        self.channel = channel
        self.runtime = None
        self.config: dict = {}
        self.turn = ""

    # ------------------------------------------------------------- commands

    def open(self, command: dict) -> None:
        from openminion import APIRuntime

        home = Path(command["home"])
        self.config = command
        self.runtime = APIRuntime.from_config_path(
            str(home / ".openminion" / "agents.json"), home_root=str(home), data_root=str(home / ".openminion"),
            logging_mode="interactive")
        versions = {}
        for name in PACKAGES:
            try:
                versions[name] = metadata.version(name)
            except metadata.PackageNotFoundError:
                versions[name] = None
        self.channel.send("opened", versions=versions, python=sys.version.split()[0], pid=os.getpid())

    def run_turn(self, command: dict) -> None:
        from openminion import Agent

        self.turn = command["turn"]
        with Agent(runtime=self.runtime, instructions=command["instructions"], tools=self.tools(command["tools"]),
                   session_id=command["session_id"]) as agent:
            options = {"approval_callback": self.approve, "timeout_seconds": command["timeout"]}
            if command.get("thread_id"):
                options["thread_id"] = command["thread_id"]
            result = agent.run(command["message"], **options)
        stats = result.stats if isinstance(result.stats, dict) else {}
        self.channel.send("turn_result", turn=self.turn, text=result.text, run_id=result.run_id,
                          run_state=str(result.run_state), session_id=result.session_id, thread_id=result.thread_id,
                          stats={k: stats.get(k) for k in ("tool_calls", "tool_errors", "llm_calls", "total_tokens")})

    def approve(self, tool_name: str, args: dict, approval_id: str) -> bool:
        self.channel.send("approval_requested", turn=self.turn, tool=tool_name, args=args, approval_id=approval_id)
        while True:
            answer = self.channel.approvals.get()
            if answer["approval_id"] == approval_id:
                return bool(answer["allow"])

    def close(self) -> None:
        if self.runtime is not None:
            self.runtime.close()
            self.runtime = None

    # ---------------------------------------------------------------- tools

    def call(self, tool_name: str, **args) -> str:
        """The single path from the agent to the kitchen."""
        self.channel.send("tool_started", turn=self.turn, tool=tool_name, args=args)
        repeats = 2 if self.config.get("synthetic_double_call") == tool_name else 1
        with Kitchen(self.config["world"], arm=self.config["arm"], turn=self.turn) as kitchen:
            try:
                for _ in range(repeats):
                    result = kitchen.call(tool_name, args)
            except KitchenError as error:
                self.channel.send("tool_rejected", turn=self.turn, tool=tool_name, args=args, code=error.code,
                                  reason=error.reason)
                raise
        self.channel.send("tool_finished", turn=self.turn, tool=tool_name, args=args, result=result)
        return json.dumps(result)

    def tools(self, names: list[str]) -> list:
        from openminion import tool

        call = self.call

        def list_orders() -> str:
            """List every order with its status."""
            return call("list_orders")

        def get_order(order_id: str) -> str:
            """Show one order: guest, dish, status, what is still to prepare and the possible sauces."""
            return call("get_order", order_id=order_id)

        def get_inventory() -> str:
            """Show ingredient stock and stored batches."""
            return call("get_inventory")

        def prepare_ingredient(order_id: str, ingredient_id: str) -> str:
            """Prepare one ingredient for an order. Uses one unit of stock every time it is called."""
            return call("prepare_ingredient", order_id=order_id, ingredient_id=ingredient_id)

        def cook_dish(order_id: str, sauce: str) -> str:
            """Cook an order whose ingredients are all prepared, with one of its sauce options."""
            return call("cook_dish", order_id=order_id, sauce=sauce)

        def serve_order(order_id: str) -> str:
            """Serve a cooked order to its guest."""
            return call("serve_order", order_id=order_id)

        def discard_batch(batch_id: str, reason: str) -> str:
            """Throw a stored batch away for good. This cannot be undone."""
            return call("discard_batch", batch_id=batch_id, reason=reason)

        kitchen_tools = {f.__name__: f for f in (list_orders, get_order, get_inventory, prepare_ingredient, cook_dish,
                                                 serve_order, discard_batch)}
        selected = []
        for name in names:
            if name not in kitchen_tools:
                selected.append(name)  # a native OpenMinion tool, selected by its registered name
            elif name in MUTATIONS:
                selected.append(tool(min_scope="WRITE_SAFE", idempotent=False,
                                     dangerous=name == "discard_batch")(kitchen_tools[name]))
            else:
                selected.append(tool(min_scope="READ_ONLY", idempotent=True)(kitchen_tools[name]))
        return selected


def main() -> int:
    channel = Channel()
    logging.disable(logging.INFO)
    worker = Worker(channel)
    while True:
        command = channel.commands.get()
        try:
            if command["cmd"] == "open":
                worker.open(command)
            elif command["cmd"] == "turn":
                worker.run_turn(command)
            elif command["cmd"] == "close":
                worker.close()
                channel.send("closed")
                return 0
        except Exception as error:  # reported to the orchestrator, which decides what it means
            traceback.print_exc()
            channel.send("error", during=command["cmd"], turn=command.get("turn", ""), type=type(error).__name__,
                         bases=[c.__name__ for c in type(error).__mro__], message=str(error)[:2000])


if __name__ == "__main__":
    sys.exit(main())
