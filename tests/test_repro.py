"""The findings in docs/findings.md must still reproduce, on both versions, with the scripts people are told to run."""

import json
import os
import subprocess

import pytest

from theseus import config
from theseus.runtime import envs

VERSIONS = (config.DEFAULT_ORIGINAL, config.DEFAULT_CANDIDATE)
REPRO = config.REPO / "repro"
SCRIPTS = sorted(p.name for p in REPRO.glob("t[0-9]*.py"))
pytestmark = [pytest.mark.sdk, pytest.mark.skipif(
    any(envs.installed_version(v) != v for v in VERSIONS), reason="run `theseus setup` first")]


def outcome(version, *command):
    done = subprocess.run([envs.python(version), *command], cwd=REPRO, capture_output=True, text=True, encoding="utf-8",
                          timeout=300, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.splitlines()[-1])


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("script", SCRIPTS)
def test_finding_reproduces(script, version):
    result = outcome(version, script)
    assert result["openminion"] == version
    assert result["reproduced"], result


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("finding", ["t04", "t05"])
def test_candidate_fix_removes_the_finding(finding, version):
    assert not outcome(version, "with_fix.py", finding)["reproduced"]
