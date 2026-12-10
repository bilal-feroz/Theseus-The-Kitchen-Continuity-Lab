"""Evidence bundles: everything needed to check, replay or repeat one experiment."""

from __future__ import annotations

import io
import json
import platform
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from theseus import __version__
from theseus.config import EVIDENCE, RUNS
from theseus.runtime import envs

if TYPE_CHECKING:
    from theseus.experiment.orchestrator import Experiment

FILES = ("manifest.json", "scenario.json", "snapshot-manifest.json", "upgrade.json", "events.jsonl",
         "control-events.jsonl", "candidate-events.jsonl", "native-events.jsonl", "wire-summary.jsonl", "ledgers.jsonl",
         "control-world-state.json", "candidate-world-state.json", "assertions.json", "report.md", "reproduce.sh")


def write_bundle(experiment: Experiment) -> Path:
    target = experiment.dir / "bundle"
    target.mkdir(exist_ok=True)
    redact = experiment.log.redact
    events = experiment.log.events
    assertions = [a.as_dict() for a in experiment.assertions]
    manifest = {
        **experiment.record, "result": experiment.result, "divergence": experiment.divergence,
        "theseus": __version__, "python": platform.python_version(), "platform": platform.system(),
        "dependencies": {v: envs.dependencies(v) for v in dict.fromkeys((experiment.original, experiment.candidate))},
        "sampling": "Set in the Ollama model file (temperature 0, seed 7)" if experiment.provider.name == "ollama" else
                    "deterministic policy, no sampling" if experiment.mode == "scripted" else "provider defaults",
        "files": list(FILES),
    }

    def save(name: str, value) -> None:
        (target / name).write_text(json.dumps(redact(value), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def save_lines(name: str, rows) -> None:
        text = "".join(json.dumps(redact(r), ensure_ascii=False) + "\n" for r in rows)
        (target / name).write_text(text, encoding="utf-8")

    save("manifest.json", manifest)
    save("scenario.json", experiment.scenario.describe())
    save("snapshot-manifest.json", experiment.manifest)
    save("upgrade.json", experiment.upgrades)
    save("assertions.json", assertions)
    save_lines("events.jsonl", events)
    for arm in ("control", "candidate"):
        # Both arms share the history before the fork, so each file tells one complete story.
        save_lines(f"{arm}-events.jsonl", (e for e in events if e["arm"] in ("lab", "baseline", arm)))
        save(f"{arm}-world-state.json", experiment.arms[arm].state if arm in experiment.arms else {})
    save_lines("native-events.jsonl", experiment.native)
    save_lines("wire-summary.jsonl", ({"arm": arm, **e} for arm, rows in experiment.wire.items() for e in rows))
    save_lines("ledgers.jsonl", ({"kitchen": arm, **o} for arm, e in experiment.arms.items() for o in e.operations))
    command = (f"theseus run {experiment.scenario.id} --original {experiment.original} --candidate {experiment.candidate} "
               f"--provider {experiment.provider.name}")
    if experiment.mode == "live":
        command += f" --model {experiment.provider.model}"
    (target / "reproduce.sh").write_text(
        "#!/usr/bin/env sh\n# Repeats this experiment from a clean checkout. Needs Python 3.11 or 3.12.\nset -eu\n"
        "python -m venv .venv\nif [ -d .venv/bin ]; then . .venv/bin/activate; else . .venv/Scripts/activate; fi\n"
        "pip install -e .\n"
        f"theseus setup --versions {experiment.original} {experiment.candidate}"
        f"{' --model' if experiment.provider.name == 'ollama' else ''}\n{command}\n", encoding="utf-8", newline="\n")
    (target / "report.md").write_text(redact.text(report(manifest, experiment.scenario.describe(), assertions)),
                                      encoding="utf-8")
    return target


def report(manifest: dict, scenario: dict, assertions: list[dict]) -> str:
    result = manifest["result"]
    mode = "LIVE MODEL" if manifest["mode"] == "live" else "SCRIPTED POLICY (no model)"
    lines = [f"# {scenario['title']}: {result['verdict']}", "", scenario["question"], ""]
    if scenario["synthetic"]:
        lines += [f"> **SYNTHETIC.** {scenario['synthetic']}", ""]
    lines += ["| | |", "|---|---|", f"| Experiment | `{manifest['experiment_id']}` |",
              f"| Original runtime | OpenMinion {manifest['original']} |",
              f"| Upgraded runtime | OpenMinion {manifest['candidate']} |",
              f"| Mode | {mode} |", f"| Provider and model | {manifest['provider']['name']}, {manifest['provider']['model']} |",
              f"| Outcome | {result['outcome']}{', ' + result['reason'] if result['reason'] else ''} |",
              f"| Duration | {result['duration_seconds']} s |", ""]
    for arm, label in (("control", "Original runtime"), ("candidate", "Upgraded runtime")):
        lines.append(f"- {label}: " + ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in result["counts"][arm].items()))
    if manifest["divergence"]:
        d = manifest["divergence"]
        lines += ["", f"**First difference, turn {d['turn']}.** Only in the original runtime: "
                      f"{', '.join(d['only_control']) or 'nothing'}. Only in the upgraded runtime: "
                      f"{', '.join(d['only_candidate']) or 'nothing'}."]
    lines += ["", "## Checks", "", "| Check | Original | Upgraded | Comparison |", "|---|---|---|---|"]
    lines += [f"| {a['title']} | {a['control']['status']} | {a['candidate']['status']} | {a['comparison']} |"
              for a in assertions]
    problems = [(a, arm) for a in assertions for arm in ("control", "candidate") if a[arm]["status"] in ("FAIL", "INCONCLUSIVE")]
    if problems:
        lines += ["", "## Not passed", ""]
        for a, arm in problems:
            check = a[arm]
            refs = f" Evidence: {', '.join(check['evidence'])}." if check["evidence"] else ""
            lines.append(f"- `{a['id']}` ({arm}, {check['status']}): {check['detail']} "
                         f"Attributed to {check['attribution']}.{refs}")
    lines += ["", "## Method", "",
              "Both arms were forked from one verified snapshot taken after every writer was closed. The candidate arm went "
              "through OpenMinion's documented upgrade; the control arm was reopened on its old version. Both then received "
              "the same messages. The checks read the kitchen ledger, the stored state and the recorded provider traffic, "
              "never the agent's prose.", "", "Repeat it with `reproduce.sh`.", ""]
    return "\n".join(lines)


def locate(experiment_id: str) -> Path | None:
    """A bundle by id: a finished local run, or one that ships with the repository."""
    if not experiment_id.replace("-", "").replace(".", "").isalnum():
        return None
    for candidate in (RUNS / experiment_id / "bundle", EVIDENCE / experiment_id):
        if (candidate / "manifest.json").exists():
            return candidate
    return None


def listing() -> list[dict]:
    found = []
    for source, pattern, root in (("local", "*/bundle/manifest.json", RUNS), ("recorded", "*/manifest.json", EVIDENCE)):
        for path in root.glob(pattern):
            m = json.loads(path.read_text(encoding="utf-8"))
            found.append({"id": path.parent.parent.name if source == "local" else path.parent.name, "source": source,
                          **{k: m[k] for k in ("scenario", "mode", "synthetic", "started_at", "original", "candidate")},
                          "model": m["provider"]["model"], "verdict": m["result"]["verdict"],
                          "outcome": m["result"]["outcome"]})
    return sorted(found, key=lambda e: e["started_at"], reverse=True)


def zipped(bundle: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            if (bundle / name).exists():
                archive.write(bundle / name, name)
    return buffer.getvalue()
