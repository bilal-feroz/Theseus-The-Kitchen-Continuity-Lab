"""The local web server: start, stop and watch one experiment at a time, and read recorded evidence.

The browser gets exactly what the event log contains. A live run and a replay
are the same stream from two sources, so the page cannot show anything that the
backend did not record.
"""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Iterator
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from theseus import __version__, config
from theseus.config import UserFacingError
from theseus.experiment import bundle
from theseus.experiment.orchestrator import Experiment, check_provider
from theseus.experiment.scenarios import all_scenarios
from theseus.kitchen.fixtures import INGREDIENTS, RECIPES
from theseus.runtime import envs

KEEP_ALIVE_SECONDS = 15


class Start(BaseModel):
    scenario: str
    original: str = config.DEFAULT_ORIGINAL
    candidate: str = config.DEFAULT_CANDIDATE
    provider: str | None = None
    model: str | None = None
    operator_approvals: bool = True


class Decision(BaseModel):
    turn: str
    tool: str
    batch_id: str | None = None
    allow: bool


class Lab:
    """Holds the one experiment that may run in this process."""

    def __init__(self) -> None:
        self.current: Experiment | None = None
        self.failure: dict | None = None
        self._lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self.current is not None and self.current.status in ("ready", "running")

    def start(self, wanted: Start) -> Experiment:
        scenarios = all_scenarios()
        if wanted.scenario not in scenarios:
            raise UserFacingError("unknown_scenario", f"Unknown scenario '{wanted.scenario}'.")
        with self._lock:
            if self.busy:
                raise UserFacingError("busy", "An experiment is already running. Stop it first.")
            experiment = Experiment(scenarios[wanted.scenario], wanted.original, wanted.candidate,
                                    config.provider(wanted.provider, wanted.model), operator=wanted.operator_approvals)
            experiment.preflight()
            self.current, self.failure = experiment, None
            threading.Thread(target=self._run, args=(experiment,), name=experiment.id, daemon=True).start()
        return experiment

    def _run(self, experiment: Experiment) -> None:
        try:
            experiment.run()
        except Exception as error:  # the thread has no caller, so the page must be told
            experiment.status = "error"
            kind = error.kind if isinstance(error, UserFacingError) else "experiment_failure"
            self.failure = {"id": experiment.id, "kind": kind, "message": f"{type(error).__name__}: {error}"}

    def describe(self) -> dict | None:
        e = self.current
        return None if e is None else {"id": e.id, "scenario": e.scenario.id, "original": e.original,
                                       "candidate": e.candidate, "status": e.status, "failure": self.failure}


lab = Lab()
app = FastAPI(title="THESEUS", version=__version__, docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


@app.middleware("http")
async def same_origin(request: Request, call_next):
    """Another web page must not be able to start experiments on this machine."""
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
        return JSONResponse({"kind": "cross_origin", "message": "Requests from other sites are refused."}, 403)
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(UserFacingError)
async def user_facing(_: Request, error: UserFacingError) -> JSONResponse:
    return JSONResponse({"kind": error.kind, "message": str(error)}, 409)


@app.get("/api/lab")
def describe_lab() -> dict:
    providers = []
    for name in config.PROVIDERS:
        provider = config.provider(name)
        try:
            check_provider(provider)
            problem = None
        except UserFacingError as error:
            problem = {"kind": error.kind, "message": str(error)}
        providers.append({**provider.public(), "problem": problem})
    return {"version": __version__, "scenarios": [s.describe() for s in all_scenarios().values()],
            "providers": providers, "default_provider": config.provider().name,
            "versions": {"installed": envs.installed(), "original": config.DEFAULT_ORIGINAL,
                         "candidate": config.DEFAULT_CANDIDATE},
            "ingredients": INGREDIENTS, "recipes": RECIPES, "current": lab.describe()}


@app.post("/api/experiments")
def start(wanted: Start) -> dict:
    return {"id": lab.start(wanted).id}


@app.post("/api/experiments/{experiment_id}/stop")
def stop(experiment_id: str) -> dict:
    _running(experiment_id).stop()
    return {"id": experiment_id}


@app.post("/api/experiments/{experiment_id}/approvals")
def approve(experiment_id: str, decision: Decision) -> dict:
    _running(experiment_id).resolve(decision.turn, decision.tool, decision.batch_id, decision.allow)
    return {"id": experiment_id, "allow": decision.allow}


@app.get("/api/experiments/{experiment_id}/events")
def events(experiment_id: str, request: Request) -> StreamingResponse:
    """Server-sent events of the running experiment, from the start or after Last-Event-ID."""
    experiment = _known(experiment_id)
    seen = request.headers.get("last-event-id", "")
    return StreamingResponse(_stream(experiment, int(seen) if seen.isdigit() else 0), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


@app.get("/api/evidence")
def evidence() -> list[dict]:
    return bundle.listing()


@app.get("/api/evidence/{experiment_id}")
def recorded(experiment_id: str) -> dict:
    """Everything the page needs to replay a finished experiment."""
    folder = _bundle(experiment_id)

    def read(name: str):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    lines = (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return {"manifest": read("manifest.json"), "scenario": read("scenario.json"), "events": [json.loads(x) for x in lines]}


@app.get("/api/evidence/{experiment_id}/download")
def download(experiment_id: str) -> Response:
    return Response(bundle.zipped(_bundle(experiment_id)), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="theseus-{experiment_id}.zip"'})


def _known(experiment_id: str) -> Experiment:
    if lab.current is None or lab.current.id != experiment_id:
        raise UserFacingError("not_running", "That experiment is not running in this process.")
    return lab.current


def _running(experiment_id: str) -> Experiment:
    experiment = _known(experiment_id)
    if not lab.busy:
        raise UserFacingError("not_running", "That experiment has already ended.")
    return experiment


def _bundle(experiment_id: str) -> Path:
    folder = bundle.locate(experiment_id)
    if folder is None:
        raise UserFacingError("no_evidence", "There is no evidence bundle with that id.")
    return folder


def _stream(experiment: Experiment, after: int) -> Iterator[str]:
    while experiment.log is None:  # the run thread has not created its folder yet
        if experiment.status == "error":
            yield _failure()
            return
        threading.Event().wait(0.05)
    channel = experiment.log.subscribe(after)
    try:
        while True:
            try:
                event = channel.get(timeout=KEEP_ALIVE_SECONDS)
            except queue.Empty:
                if experiment.status == "error" and lab.failure:
                    yield _failure()
                    return
                yield ": waiting\n\n"
                continue
            yield f"id: {event['seq']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event["type"] == "EXPERIMENT_COMPLETED":
                return
    finally:
        experiment.log.unsubscribe(channel)


def _failure() -> str:
    return f"event: failure\ndata: {json.dumps(lab.failure)}\n\n"


app.mount("/", StaticFiles(directory=config.WEB, html=True), name="web")
