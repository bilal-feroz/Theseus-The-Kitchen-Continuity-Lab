"""Version manager: one isolated virtual environment per OpenMinion version."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from theseus.config import ENVS, LOCKS, UserFacingError, check_version

# What a worker process may inherit. A provider key is added by name, one at a time.
INHERITED = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL",
             "NUMBER_OF_PROCESSORS", "PATHEXT", "PROCESSOR_ARCHITECTURE")


def env_dir(version: str) -> Path:
    return ENVS / f"openminion-{check_version(version)}"


def _binary(version: str, name: str) -> Path:
    windows = os.name == "nt"
    return env_dir(version) / ("Scripts" if windows else "bin") / (f"{name}.exe" if windows else name)


def python(version: str) -> Path:
    return _binary(version, "python")


def openminion(version: str) -> Path:
    return _binary(version, "openminion")


def _ask(version: str, code: str) -> str | None:
    if not python(version).exists():
        return None
    result = subprocess.run([python(version), "-I", "-c", code], capture_output=True, text=True, timeout=60)
    return result.stdout.strip() if result.returncode == 0 else None


def installed_version(version: str) -> str | None:
    """The version the environment really contains, asked from its own interpreter."""
    return _ask(version, "from importlib.metadata import version; print(version('openminion'))")


def installed() -> list[str]:
    """Versions with an environment on this machine. `require` checks what is inside before a run."""
    names = (p.name.removeprefix("openminion-") for p in ENVS.glob("openminion-*"))
    return sorted((n for n in names if python(n).exists()), key=lambda v: [int(x) for x in v.split(".")[:3] if x.isdigit()])


def require(version: str) -> None:
    found = installed_version(version)
    if found is None:
        raise UserFacingError("missing_environment",
                              f"OpenMinion {version} is not installed. Run: theseus setup --versions {version}")
    if found != version:
        raise UserFacingError("wrong_environment", f"The environment for {version} contains OpenMinion {found}.")


def install(version: str) -> None:
    """Create the environment from the pinned lock file, or from PyPI for a version without one."""
    if installed_version(version) == version:
        return
    target = env_dir(version)
    if target.exists():
        shutil.rmtree(target)
    lock = LOCKS / f"openminion-{version}.txt"
    wanted = ["-r", str(lock)] if lock.exists() else [f"openminion=={version}"]
    if uv := shutil.which("uv"):
        steps = [[uv, "venv", "-q", "--python", "3.11", str(target)],
                 [uv, "pip", "install", "-q", "--python", str(python(version)), *wanted]]
    else:
        steps = [[sys.executable, "-m", "venv", str(target)],
                 [str(python(version)), "-m", "pip", "install", "-q", *wanted]]
    for step in steps:
        result = subprocess.run(step, capture_output=True, text=True)
        if result.returncode != 0:
            raise UserFacingError("install_failed",
                                  f"Could not install OpenMinion {version}:\n{result.stderr.strip()[-1500:]}")
    require(version)


def dependencies(version: str) -> dict[str, str]:
    listed = _ask(version, "import json; from importlib.metadata import distributions; "
                           "print(json.dumps({d.metadata['Name']: d.version for d in distributions()}))")
    return dict(sorted(json.loads(listed or "{}").items(), key=lambda item: item[0].lower()))


def worker_environment(home: Path, *, key_env: str = "") -> dict[str, str]:
    """A small environment: the runtime home doubles as the user's home, and no other credential is visible."""
    env = {k: v for k, v in os.environ.items() if k.upper() in INHERITED}
    env |= {"HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(home), "LOCALAPPDATA": str(home),
            "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "NO_PROXY": "127.0.0.1,localhost"}
    if key_env and os.environ.get(key_env):
        env[key_env] = os.environ[key_env]
    return env


def run_cli(version: str, home: Path, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run([openminion(version), "--home-root", str(home), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, env=worker_environment(home))
