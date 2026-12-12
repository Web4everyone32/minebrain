from __future__ import annotations

import asyncio
import base64
import json
import time

import pytest
from fastapi.testclient import TestClient

from apps.api import main as api
from apps.mcp.server import create_server
from core.jobs import JobManager
from core.providers.base import ScriptedProvider
from core.service import Forbidden, MineBrainService, ServiceError
from tests.unit.test_runtime_harness import FakeProvider, FakeSession, START

T = {"edition": "java", "version": "fixture-new"}


@pytest.fixture
def svc(store):
    return MineBrainService(store)


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setattr(api, "get_store", lambda: store)
    monkeypatch.delenv("MINEBRAIN_API_TOKEN", raising=False)
    monkeypatch.delenv("MINEBRAIN_ALLOW_LOCAL_SANDBOX", raising=False)
    monkeypatch.setattr("harness.sandbox.server.SandboxServer.docker_available", staticmethod(lambda: False))
    return TestClient(api.app)


def test_service_never_assumes_a_version(svc):
    with pytest.raises(ServiceError):
        svc.validate_command("java", "", ["kill"])
    with pytest.raises(ServiceError):
        svc.command_syntax("bedrock", "fixture-new", "kill")


def test_runtime_needs_operator_permission(svc, monkeypatch):
    monkeypatch.delenv("MINEBRAIN_ALLOW_LOCAL_SANDBOX", raising=False)
    monkeypatch.setattr("harness.sandbox.server.SandboxServer.docker_available", staticmethod(lambda: False))
    with pytest.raises(Forbidden):
        svc.execute_command_sandbox("java", "fixture-new", ["kill"])
    with pytest.raises(Forbidden):
        svc.ingest("java", "26.4", allow_download=False)


def test_runtime_factory_is_used_and_evidence_saved(store):
    svc = MineBrainService(store, runtime_factory=lambda: FakeProvider(FakeSession(START)))
    res = svc.validate_command("java", "fixture-new", ["setblock 0 0 0 minecraft:stone"], runtime=True)
    assert svc.get_evidence(res["evidence_id"])["result"]["label"] == res["label"]
    with pytest.raises(ServiceError):
        svc.get_evidence("../../etc")


def test_bad_criteria_are_refused(svc):
    with pytest.raises(ServiceError):
        svc.validate_command("java", "fixture-new", ["kill"], expectations=[{"kind": "block_placed"}])


def test_compare_refuses_same_version(svc):
    diff = svc.compare_versions("java", "fixture-old", "fixture-new")
    assert set(diff["commands"]) == {"added", "removed", "changed"}
    with pytest.raises(ValueError):
        svc.compare_versions("java", "fixture-new", "fixture-new")


def test_api_guards(client):
    assert client.post("/commands/validate", content=json.dumps(T | {"commands": ["kill"]}),
                       headers={"content-type": "text/plain"}).status_code == 415
    assert client.get("/versions", headers={"host": "evil.example"}).status_code == 400
    assert client.post("/commands/execute", json=T | {"commands": ["kill"]}).status_code == 403
    assert client.post("/knowledge/ingest", json=T).status_code == 403
    assert client.get("/versions/java/fixture-new/commands/nope").status_code == 404
    assert client.get("/projects/..%2F..").status_code in (404, 422)


def test_api_token(client, monkeypatch):
    monkeypatch.setenv("MINEBRAIN_API_TOKEN", "s3cret")
    assert client.get("/versions").status_code == 401
    assert client.get("/versions", headers={"authorization": "Bearer s3cret"}).status_code == 200


def _finished(client, job_id):
    for _ in range(200):
        job = client.get(f"/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_api_job_and_event_stream(client):
    # The fixture namespace has no datapack layout, so the job ends in a clear refusal.
    spec = {"name": "p", "namespace": "demo", "functions": {"go": ["kill @e[type=minecraft:pig]"]}}
    r = client.post("/datapacks/generate", json=T | {"spec": spec})
    assert r.status_code == 202
    job = _finished(client, r.json()["job_id"])
    assert job["status"] == "error" and "re-ingest" in job["error"], job
    stream = client.get(f"/jobs/{job['id']}/events").text
    assert "data:" in stream and "event: end" in stream


def test_job_manager_reports_results_and_events():
    jobs = JobManager(workers=1)
    job = jobs.submit("x", lambda emit: (emit({"stage": "half"}), 42)[1])
    for _ in range(200):
        events, finished = jobs.wait_events(job, 0, timeout=0.05)
        if finished:
            break
    assert job.result == 42 and [e["stage"] for e in job.events] == ["running", "half", "done"]


def test_api_projects(client):
    assert client.post("/projects", json={"name": "demo"}).status_code == 201
    assert client.post("/projects", json={"name": "../x"}).status_code == 422
    assert [p["name"] for p in client.get("/projects").json()] == ["demo"]
    assert client.get("/agents/status").json()["agents"]


def test_mcp_exposes_every_spec_tool_and_reports_refusals(svc):
    server = create_server(svc)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {
        "list_minecraft_versions", "get_version_capabilities", "get_command_syntax", "search_documentation",
        "search_registry", "compare_versions", "validate_command", "validate_datapack", "generate_datapack",
        "execute_command_sandbox", "run_behavioural_tests", "migrate_datapack", "explain_error",
        "get_test_evidence"}
    out = asyncio.run(server.call_tool("get_command_syntax", {"edition": "java", "version": "",
                                                             "command": "kill"}))
    assert "never" in str(out) or "assumed" in str(out)


def test_generation_is_audited_on_disk_even_with_a_progress_listener(store):
    provider = ScriptedProvider([{"clarification_needed": "where?", "summary": "s", "acceptance": []}])
    svc = MineBrainService(store, provider_factory=lambda name, model: provider)
    seen = []
    svc.generate_command("java", "fixture-new", "place a block", audit=seen.append)
    logged = "".join(f.read_text(encoding="utf-8") for f in (store.root / "audit").glob("*.jsonl"))
    assert seen and '"stage": "finish"' in logged


def test_user_api_key_reaches_the_provider_and_is_stored_nowhere(client, store, monkeypatch):
    seen = {}

    def factory(name, model, api_key=None):
        seen["key"] = api_key
        return ScriptedProvider([{"clarification_needed": "where?", "summary": "s", "acceptance": []}])

    svc = MineBrainService(store, provider_factory=factory)
    monkeypatch.setitem(api.app.dependency_overrides, api.service, lambda: svc)
    body = {"edition": "java", "version": "fixture-new", "request": "place a block",
            "provider": "openai", "model": "some-model"}
    secret = "sk-test-not-a-real-key"
    job_id = client.post("/commands/generate", json=body, headers={"X-Provider-Key": secret}).json()["job_id"]
    for _ in range(200):
        job = client.get(f"/jobs/{job_id}")
        if job.json()["status"] in ("done", "error"):
            break
        time.sleep(0.02)
    assert seen["key"] == secret and job.json()["status"] == "done"
    assert secret not in job.text
    assert all(secret not in f.read_text(encoding="utf-8", errors="replace")
               for f in store.root.rglob("*") if f.is_file())

    bad = client.post("/commands/generate", json=body, headers={"X-Provider-Key": "has space inside"})
    assert bad.status_code == 400 and "has space" not in bad.text


def test_provider_errors_do_not_repeat_the_key(monkeypatch):
    import io
    import urllib.error

    from core.providers.base import ProviderError
    from core.providers.openai_compat import OpenAIProvider

    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b"bad key sk-test-abc123"))

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(ProviderError) as e:
        OpenAIProvider(model="m", api_key="sk-test-abc123").complete_json("s", "u", {})
    assert "abc123" not in str(e.value) and "401" in str(e.value)
