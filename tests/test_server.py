"""The API behind the page: what it refuses, and that a verdict only exists where evidence does."""

import json

import pytest
from fastapi.testclient import TestClient

from theseus import config
from theseus.config import UserFacingError
from theseus.experiment import orchestrator
from theseus.runtime import envs
from theseus.server import app as server


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "lab", server.Lab())
    return TestClient(server.app)


def start(client, **wanted):
    return client.post("/api/experiments", json={"scenario": "side-effects", "provider": "scripted", **wanted})


def test_the_page_and_the_lab_description(client):
    assert "<canvas" in client.get("/").text
    lab = client.get("/api/lab").json()
    assert [s["id"] for s in lab["scenarios"]][:1] == ["session-continuity"]
    assert next(p for p in lab["providers"] if p["name"] == "scripted")["problem"] is None
    assert "key" not in {k for p in lab["providers"] for k in p}


def test_nothing_starts_without_its_prerequisites(client, monkeypatch):
    monkeypatch.setattr(envs, "installed_version", lambda version: None)
    answer = start(client)
    assert (answer.status_code, answer.json()["kind"]) == (409, "missing_environment")
    assert client.get("/api/lab").json()["current"] is None


@pytest.mark.parametrize("wanted, kind", [
    ({"scenario": "no-such"}, "unknown_scenario"), ({"provider": "no-such"}, "unsupported_provider"),
    ({"original": "latest"}, "bad_version"),
])
def test_each_mistake_has_its_own_name(client, wanted, kind):
    assert start(client, **wanted).json()["kind"] == kind


def test_a_missing_key_a_bad_key_and_a_dead_provider_are_told_apart(monkeypatch):
    import urllib.error
    import urllib.request

    def kind(provider, outcome=None):
        def answer(*args, **kwargs):
            raise outcome
        monkeypatch.setattr(urllib.request, "urlopen", answer)
        with pytest.raises(UserFacingError) as error:
            orchestrator.check_provider(provider)
        return error.value.kind

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert kind(config.provider("openai")) == "no_provider"
    monkeypatch.setenv("OPENAI_API_KEY", "x" * 20)
    assert kind(config.provider("openai"), urllib.error.HTTPError("u", 401, "no", {}, None)) == "invalid_credentials"
    assert kind(config.provider("openai"), urllib.error.HTTPError("u", 503, "no", {}, None)) == "provider_unavailable"
    assert kind(config.provider("ollama"), ConnectionRefusedError()) == "no_provider"


def test_other_sites_cannot_start_experiments(client):
    answer = client.post("/api/experiments", json={"scenario": "side-effects"}, headers={"origin": "https://example.com"})
    assert answer.status_code == 403
    assert client.get("/api/lab", headers={"host": "example.com"}).status_code == 400


def test_unknown_evidence_has_no_verdict(client):
    for path in ("no-such-run", "no-such-run/download"):
        assert client.get(f"/api/evidence/{path}").status_code in (404, 409)


def test_a_crash_is_reported_as_a_failure_and_never_as_a_result(client, monkeypatch, tmp_path):
    monkeypatch.setattr(orchestrator.Experiment, "preflight", lambda self: None)

    def crash(self):
        raise RuntimeError("broken")

    monkeypatch.setattr(orchestrator.Experiment, "run", crash)
    experiment = start(client).json()["id"]
    body = client.get(f"/api/experiments/{experiment}/events").text
    assert "event: failure" in body
    failure = json.loads(body.split("data: ")[-1])
    assert failure["kind"] == "experiment_failure"
    assert "EXPERIMENT_COMPLETED" not in body
