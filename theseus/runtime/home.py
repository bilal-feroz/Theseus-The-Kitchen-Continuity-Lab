"""Runtime homes: created by OpenMinion's own CLI, then pointed at this experiment."""

from __future__ import annotations

import json
from pathlib import Path

from theseus.config import Provider, UserFacingError
from theseus.kitchen.world import MUTATIONS
from theseus.runtime import envs

MAIN_DB = Path(".openminion") / "state" / "openminion.db"


def config_path(home: Path) -> Path:
    return home / ".openminion" / "agents.json"


def policy_rules() -> list[dict]:
    """Routine kitchen work runs; throwing stock away asks a person. Enforced by OpenMinion, not by the tools."""
    modes = {name: "ask" if name == "discard_batch" else "auto" for name in MUTATIONS}
    modes["memory.write"] = "auto"
    return [{"match": {"tool_name": name}, "mode": mode} for name, mode in modes.items()]


def create(version: str, home: Path, provider: Provider, tap_url: str) -> None:
    home.mkdir(parents=True, exist_ok=False)
    result = envs.run_cli(version, home, "config", "init", "--provider", provider.section, "--force")
    if result.returncode != 0 or not config_path(home).exists():
        raise UserFacingError("runtime_startup",
                              f"`openminion config init` failed on {version}:\n{result.stderr.strip()[-1500:]}")
    config = json.loads(config_path(home).read_text(encoding="utf-8"))
    config["providers"][provider.section] |= {"model": provider.model, "timeout_seconds": 600,
                                              "tool_call_strategy": "native"}
    config["gateway"]["api_turn_timeout_seconds"] = 900
    config["runtime"]["brain_turn_timeout_seconds"] = 900
    config["action_policy"] |= {"mode": "auto", "default_action": "require_confirm", "rules": policy_rules()}
    config_path(home).write_text(json.dumps(config, indent=2), encoding="utf-8")
    retarget(home, provider.section, tap_url)


def retarget(home: Path, section: str, tap_url: str) -> dict:
    """Point a home at its own database and its own provider tap.

    `config init` stores an absolute `storage.path`. A copied home keeps the
    path of the original and then writes into the original's database, so every
    fork has to go through here before anything opens it.
    """
    changed = {"storage.path": str(home / MAIN_DB), f"providers.{section}.base_url": tap_url}
    config = json.loads(config_path(home).read_text(encoding="utf-8"))
    config["storage"]["path"] = changed["storage.path"]
    config["providers"][section]["base_url"] = tap_url
    config_path(home).write_text(json.dumps(config, indent=2), encoding="utf-8")
    return changed


def policy(home: Path) -> dict:
    """The action policy as stored in the home, for comparing arms."""
    return json.loads(config_path(home).read_text(encoding="utf-8"))["action_policy"]
