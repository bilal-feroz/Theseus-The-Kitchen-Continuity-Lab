"""Command line: set up the environments, run experiments, serve the lab.

Exit codes of `theseus run`
    0  every check passed
    1  at least one check failed
    2  inconclusive, incomplete or stopped
    3  the experiment could not run: missing environment, provider or runtime start
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter

from theseus import config
from theseus.config import UserFacingError
from theseus.experiment.scenarios import all_scenarios
from theseus.runtime import envs

EXIT = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}
MODEL_BASE = "qwen2.5:3b"


def setup(args: argparse.Namespace) -> int:
    for version in args.versions:
        print(f"OpenMinion {version}: ", end="", flush=True)
        envs.install(version)
        print(f"ready in {envs.env_dir(version)}")
    if args.model:
        ollama = shutil.which("ollama")
        if not ollama:
            raise UserFacingError("no_provider", "Ollama is not installed. See https://ollama.com, or use --provider scripted.")
        name = config.provider("ollama").model
        print(f"Ollama model {name}: built from {MODEL_BASE} with a fixed seed and temperature 0 "
              "(downloads about 1.9 GB if it is missing)")
        result = subprocess.run([ollama, "create", name, "-f", str(config.LOCKS / "Modelfile")])
        if result.returncode != 0:
            raise UserFacingError("missing_model", f"`ollama create {name}` failed.")
    return 0


def run(args: argparse.Namespace) -> int:
    from theseus.experiment.orchestrator import Experiment

    scenarios = all_scenarios()
    wanted = [s for s in scenarios if not scenarios[s].synthetic] if args.scenario == "all" else [args.scenario]
    if unknown := [s for s in wanted if s not in scenarios]:
        raise UserFacingError("unknown_scenario", f"Unknown scenario '{unknown[0]}'. Known: all, {', '.join(scenarios)}")
    provider = config.provider(args.provider, args.model)
    verdicts: list[str] = []
    errors = 0
    for name in wanted:
        for _ in range(args.repeat):
            experiment = Experiment(scenarios[name], args.original, args.candidate, provider)
            if not args.json:
                print(f"\n{scenarios[name].title}  ({args.original} to {args.candidate}, {experiment.mode}, {provider.model})")
            result = experiment.run()
            verdicts.append(result["verdict"])
            errors += result["outcome"] == "error"
            if args.json:
                print(json.dumps({"experiment_id": experiment.id, "scenario": name, **result}))
                continue
            for a in experiment.assertions:
                print(f"  {a.control.status:<13}{a.candidate.status:<13}{a.title}")
                for arm in ("control", "candidate"):
                    check = getattr(a, arm)
                    if check.status in ("FAIL", "INCONCLUSIVE") and (arm == "control" or check != a.control):
                        print(f"  {'':<26}  {arm}: {check.detail} [{check.attribution}]")
            print(f"  {result['verdict']} in {result['duration_seconds']} s. {result['reason']}\n  {experiment.dir / 'bundle'}")
    if len(verdicts) > 1 and not args.json:
        print("\n" + ", ".join(f"{n} {v}" for v, n in Counter(verdicts).items()) + f" in {len(verdicts)} experiments")
    if errors:
        return 3
    return 1 if "FAIL" in verdicts else 2 if "INCONCLUSIVE" in verdicts else 0


def serve(args: argparse.Namespace) -> int:
    import uvicorn

    print(f"THESEUS is at http://127.0.0.1:{args.port}")
    uvicorn.run("theseus.server.app:app", host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def list_scenarios(args: argparse.Namespace) -> int:
    for s in all_scenarios().values():
        print(f"{s.id:<24}{s.question}{'  [synthetic]' if s.synthetic else ''}")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="theseus", description="Behavioural compatibility tests for persistent OpenMinion agents.")
    commands = top.add_subparsers(dest="command", required=True)
    versions = [config.DEFAULT_ORIGINAL, config.DEFAULT_CANDIDATE]

    p = commands.add_parser("setup", help="create one isolated environment per OpenMinion version")
    p.add_argument("--versions", nargs="+", default=versions)
    p.add_argument("--model", action="store_true", help="also build the local Ollama model for live runs")
    p.set_defaults(action=setup)

    p = commands.add_parser("run", help="run one scenario, or all of them", epilog=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scenario", help="a scenario id, or 'all' (leaves out the synthetic one)")
    p.add_argument("--original", default=versions[0])
    p.add_argument("--candidate", default=versions[1])
    p.add_argument("--provider", help=f"one of {', '.join(config.PROVIDERS)} (default: THESEUS_PROVIDER or ollama)")
    p.add_argument("--model", help="model name at that provider")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--json", action="store_true", help="one JSON object per experiment")
    p.set_defaults(action=run)

    p = commands.add_parser("serve", help="open the lab in the browser")
    p.add_argument("--port", type=int, default=8321)
    p.set_defaults(action=serve)

    commands.add_parser("scenarios", help="list the scenarios").set_defaults(action=list_scenarios)
    return top


def main(argv: list[str] | None = None) -> int:
    config.load_dotenv()
    args = parser().parse_args(argv)
    try:
        return args.action(args)
    except UserFacingError as error:
        print(f"{error.kind}: {error}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 2


if __name__ == "__main__":
    sys.exit(main())
