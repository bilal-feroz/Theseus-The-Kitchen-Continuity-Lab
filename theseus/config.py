"""Paths, versions and provider settings. Everything is overridable by environment variables."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("THESEUS_STATE_DIR", REPO / ".theseus"))
ENVS, RUNS = STATE / "envs", STATE / "runs"
EVIDENCE = REPO / "evidence"
LOCKS = REPO / "envs"
WEB = REPO / "web"

DEFAULT_ORIGINAL, DEFAULT_CANDIDATE = "0.1.24", "0.1.25"
VERSIONS = (DEFAULT_ORIGINAL, DEFAULT_CANDIDATE, "0.1.26", "0.1.27")
VERSION = re.compile(r"^\d+\.\d+\.\d+([ab]\d+|rc\d+|\.post\d+)?$")
SCRIPTED = "scripted"


class UserFacingError(Exception):
    """Something the operator can act on. `kind` keeps the causes apart in the UI and the CLI."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def load_dotenv(path: Path = REPO / ".env") -> None:
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and value.strip() and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))


@dataclass(frozen=True)
class Provider:
    """One OpenMinion provider section. `key_env` names the variable that holds the key, never the key."""

    name: str
    base_url: str
    model: str
    key_env: str = ""
    verified: bool = False

    @property
    def key(self) -> str:
        return os.environ.get(self.key_env, "") if self.key_env else ""

    @property
    def section(self) -> str:
        """The scripted policy answers in Ollama's wire format, so it uses that provider section."""
        return "ollama" if self.name == SCRIPTED else self.name

    def public(self) -> dict:
        return {"name": self.name, "model": self.model, "base_url": self.base_url, "key_env": self.key_env,
                "key_present": bool(self.key), "verified": self.verified}


# `verified` means a live experiment was completed through that provider with this project.
_DEFAULTS = {
    "ollama": ("http://127.0.0.1:11434", "theseus-qwen2.5:3b", "", True),
    "openai": ("https://api.openai.com/v1", "gpt-4.1-mini", "OPENAI_API_KEY", False),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4.1-mini", "OPENROUTER_API_KEY", False),
    "cortensor": ("http://127.0.0.1:8080/api/v2/completions", "gpt-oss-20b", "CORTENSOR_API_KEY", False),
}
PROVIDERS = (*_DEFAULTS, SCRIPTED)


def provider(name: str | None = None, model: str | None = None) -> Provider:
    name = (name or os.environ.get("THESEUS_PROVIDER") or "ollama").strip().lower()
    if name == SCRIPTED:
        return Provider(SCRIPTED, "", "scripted-kitchen-policy", verified=True)
    if name not in _DEFAULTS:
        raise UserFacingError("unsupported_provider",
                              f"Provider '{name}' is not supported. Use one of: {', '.join(PROVIDERS)}.")
    url, default_model, key_env, verified = _DEFAULTS[name]
    configured = (os.environ.get("THESEUS_PROVIDER") or "ollama").strip().lower() == name
    return Provider(name, ((configured and os.environ.get("THESEUS_BASE_URL")) or url).rstrip("/"),
                    model or (configured and os.environ.get("THESEUS_MODEL")) or default_model, key_env, verified)


def check_version(version: str) -> str:
    if not VERSION.match(version):
        raise UserFacingError("bad_version", f"'{version}' is not an OpenMinion release version such as 0.1.25.")
    return version
