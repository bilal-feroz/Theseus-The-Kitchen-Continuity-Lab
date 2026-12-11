"""Run a repro with a candidate fix applied in memory: `python with_fix.py t04` or `t05`.

Both fixes are a few lines. They are patched into this process only; the lab itself always runs the published packages.
A fix works when the script then prints "reproduced": false.
"""

import runpy
import sys
from pathlib import Path

import harness  # noqa: F401  isolates the user profile before OpenMinion is imported


def t04() -> None:
    """Hand the configured temperature to the client, which already knows how to merge `generation_defaults`.

    This is the simple version. It is not safe on its own: see followup/temperature_1081.py and openminion#1081.
    """
    from openminion.modules.llm.providers import factory

    build = factory._runtime_llmctl_config

    def with_defaults(**kwargs):
        config = build(**kwargs)
        config["llmctl"]["generation_defaults"] = {"temperature": kwargs["provider_payload"].get("temperature")}
        return config

    factory._runtime_llmctl_config = with_defaults


def t05() -> None:
    """Keep the runtime's notes about itself out of "Agent Memory". They have their own section in the prompt."""
    from openminion.modules.memory.surfacing.agent_context import ContextBuildersMixin

    select = ContextBuildersMixin._memory_records_for_context

    def without_critiques(self, **kwargs):
        agent, *rest = select(self, **kwargs)
        return [r for r in agent if str(getattr(r, "type", "")) != "post_completion_critique"], *rest

    ContextBuildersMixin._memory_records_for_context = without_critiques


if __name__ == "__main__":
    name = sys.argv[1]
    {"t04": t04, "t05": t05}[name]()
    runpy.run_path(str(next(Path(__file__).parent.glob(f"{name}_*.py"))), run_name="__main__")
