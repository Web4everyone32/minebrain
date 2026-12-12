"""MineBrain REST API.

A local, single-user API. Bind it to 127.0.0.1 (the uvicorn default). It only
accepts Host headers for this machine (blocks DNS rebinding) and only JSON
bodies on writes (blocks cross-site form posts). Set MINEBRAIN_API_TOKEN to
also require `Authorization: Bearer <token>`.

Slow operations (anything that runs a server or calls a model) return a job;
poll `GET /jobs/{id}` or stream `GET /jobs/{id}/events`.

Run: uvicorn apps.api.main:app
"""

from __future__ import annotations

import hmac
import json
import os
import re
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Header, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.jobs import JobManager, JobQueueFull
from core.providers.base import ProviderError
from core.service import PROVIDERS, Forbidden, MineBrainService, NotFound
from knowledge.store import KnowledgeStore

MAX_BODY = 24_000_000

app = FastAPI(title="MineBrain", version="0.2.0")
_hosts = [h for h in os.environ.get("MINEBRAIN_ALLOWED_HOSTS", "").split(",") if h]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver", *_hosts])
jobs = JobManager()


def get_store() -> KnowledgeStore:
    return KnowledgeStore()


def service() -> MineBrainService:
    return MineBrainService(get_store())


@app.middleware("http")
async def guard(request: Request, call_next):
    token = os.environ.get("MINEBRAIN_API_TOKEN")
    if token:
        given = request.headers.get("authorization", "")
        is_page = request.method == "GET" and (request.url.path == "/" or request.url.path.startswith("/ui"))
        if not is_page and not hmac.compare_digest(given, f"Bearer {token}"):
            return JSONResponse({"detail": "missing or wrong API token"}, status_code=401)
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"detail": "send application/json"}, status_code=415)
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
            return JSONResponse({"detail": "request body too large or of unknown length"}, status_code=413)
    return await call_next(request)


@app.exception_handler(ValueError)
async def refused(request: Request, exc: ValueError):
    status = 404 if isinstance(exc, NotFound) else 403 if isinstance(exc, Forbidden) else 422
    return JSONResponse({"detail": str(exc)}, status_code=status)


@app.exception_handler(ProviderError)
async def provider_failed(request: Request, exc: ProviderError):
    return JSONResponse({"detail": str(exc)}, status_code=502)


# ---------------------------------------------------------------- schemas
class Target(BaseModel):
    edition: str = Field(description="'java' or 'bedrock' - never inferred")
    version: str = Field(description="exact version id, e.g. '26.4'")


class Criterion(BaseModel):
    kind: Literal["biome_change", "block_placed", "entity_present", "entity_absent", "score_in_range"]
    x: int | None = None
    y: int | None = None
    z: int | None = None
    id: str | None = None
    selector: str | None = None
    objective: str | None = None
    range: str | None = None


class ValidateRequest(Target):
    commands: list[str] = Field(min_length=1, max_length=200)
    context: Literal["function", "chat"] = "function"
    record: bool = True


class ExecuteRequest(Target):
    commands: list[str] = Field(min_length=1, max_length=200)
    expectations: list[Criterion] = Field(default_factory=list, max_length=10)


class GenerateRequest(Target):
    request: str = Field(min_length=1, max_length=4000)
    provider: Literal["claude", "openai", "gemini", "ollama", "lmstudio"] = "claude"
    model: str | None = Field(default=None, max_length=100)
    project: str | None = Field(default=None, max_length=64)
    runtime: bool = False
    max_attempts: int = Field(default=3, ge=1, le=5)


class IngestRequest(Target):
    allow_download: bool = False


class SearchRequest(Target):
    query: str = Field(min_length=1, max_length=200)


class DatapackGenerateRequest(Target):
    spec: dict[str, Any]
    runtime: bool = False
    entry: str | None = None
    expectations: list[Criterion] = Field(default_factory=list, max_length=10)


class DatapackValidateRequest(Target):
    zip_base64: str
    runtime: bool = False
    entry: str | None = None
    expectations: list[Criterion] = Field(default_factory=list, max_length=10)


class MigrateRequest(BaseModel):
    edition: str
    source_version: str
    target_version: str
    zip_base64: str


class ProjectRequest(BaseModel):
    name: str = Field(max_length=64)


class GateOut(BaseModel):
    gate: str
    status: str
    summary: str
    evidence: dict[str, Any]


class ValidateResponse(BaseModel):
    target: str
    label: str
    gates: list[GateOut]
    commands: list[dict[str, Any]]
    evidence_id: str


class JobRef(BaseModel):
    job_id: str
    status: str


class VersionSummary(BaseModel):
    namespace: str
    edition: str
    version: str
    support_state: str | None
    knowledge: list[str]


class VersionDetail(VersionSummary):
    records: list[dict[str, Any]]
    manifest: dict[str, Any] | None = None


def _criteria(items: list[Criterion]) -> list[dict[str, Any]]:
    return [c.model_dump() for c in items]


def _start(kind: str, fn) -> JobRef:
    try:
        job = jobs.submit(kind, fn)
    except JobQueueFull as e:
        raise HTTPException(429, str(e)) from None
    return JobRef(job_id=job.id, status=job.status)


# ---------------------------------------------------------------- versions
@app.get("/versions", response_model=list[VersionSummary])
def list_versions() -> list[VersionSummary]:
    store = get_store()
    out = []
    for ref in store.namespaces():
        vk = store.version(ref)
        st = vk.support_state()
        out.append(VersionSummary(namespace=ref.namespace, edition=ref.edition.value, version=ref.version,
                                  support_state=st.value if st else None, knowledge=vk.kinds()))
    return out


@app.get("/versions/{edition}/{version}", response_model=VersionDetail)
def get_version(edition: str, version: str, svc: MineBrainService = Depends(service)) -> VersionDetail:
    ref = svc._ref(edition, version)
    vk = svc.store.version(ref)
    manifest_entry = next(({"type": e["type"], "releaseTime": e["release_time"]}
                           for e in svc.list_versions(include_snapshots=True, limit=1000)["official_java"]
                           if ref.edition.value == "java" and e["version"] == ref.version), None)
    if not vk.kinds() and manifest_entry is None:
        raise HTTPException(404, f"{ref} is unknown")
    st = vk.support_state()
    return VersionDetail(namespace=ref.namespace, edition=ref.edition.value, version=ref.version,
                         support_state=st.value if st else None, knowledge=vk.kinds(),
                         records=[vk.record(k).to_json() for k in vk.kinds()], manifest=manifest_entry)


@app.get("/versions/{edition}/{version}/commands")
def commands(edition: str, version: str, svc: MineBrainService = Depends(service)) -> list[str]:
    return svc.command_list(edition, version)


@app.get("/versions/{edition}/{version}/commands/{command}")
def command_syntax(edition: str, version: str, command: str, svc: MineBrainService = Depends(service)):
    return svc.command_syntax(edition, version, command)


@app.get("/compare")
def compare(edition: str, source: str, target: str, svc: MineBrainService = Depends(service)):
    return svc.compare_versions(edition, source, target)


# ---------------------------------------------------------------- knowledge
@app.post("/knowledge/search")
def knowledge_search(req: SearchRequest, svc: MineBrainService = Depends(service)):
    return svc.search(req.edition, req.version, req.query)


@app.post("/knowledge/ingest", response_model=JobRef, status_code=202)
def knowledge_ingest(req: IngestRequest, svc: MineBrainService = Depends(service)) -> JobRef:
    if not req.allow_download:
        raise Forbidden("ingestion downloads the official server jar; pass allow_download=true")
    return _start("ingest", lambda emit: svc.ingest(req.edition, req.version, allow_download=True))


# ---------------------------------------------------------------- commands
@app.post("/commands/validate", response_model=ValidateResponse)
def validate_commands(req: ValidateRequest, svc: MineBrainService = Depends(service)) -> ValidateResponse:
    res = svc.validate_command(req.edition, req.version, req.commands, context=req.context,
                               record=req.record)
    return ValidateResponse(**res)


@app.post("/commands/execute", response_model=JobRef, status_code=202)
def execute_commands(req: ExecuteRequest, svc: MineBrainService = Depends(service)) -> JobRef:
    svc._runtime(True)  # refuse now, not inside the job, if no sandbox is permitted
    return _start("execute", lambda emit: svc.validate_command(
        req.edition, req.version, req.commands, runtime=True, expectations=_criteria(req.expectations)))


@app.post("/tests/run", response_model=JobRef, status_code=202)
def run_tests(req: ExecuteRequest, svc: MineBrainService = Depends(service)) -> JobRef:
    if not req.expectations:
        raise HTTPException(422, "supply at least one behaviour criterion")
    svc._runtime(True)
    return _start("tests", lambda emit: svc.run_behavioural_tests(
        req.edition, req.version, req.commands, _criteria(req.expectations)))


@app.post("/commands/generate", response_model=JobRef, status_code=202)
def generate_commands(req: GenerateRequest, svc: MineBrainService = Depends(service),
                      x_provider_key: str | None = Header(default=None)) -> JobRef:
    # A header, not a body field, so the key never appears in validation errors or job data.
    key = (x_provider_key or "").strip() or None
    if key and not re.fullmatch(r"[\x21-\x7e]{1,400}", key):
        raise HTTPException(400, "the API key contains characters a key cannot have")
    if req.runtime:
        svc._runtime(True)
    return _start("generate", lambda emit: svc.generate_command(
        req.edition, req.version, req.request, provider=req.provider, model=req.model, project=req.project,
        runtime=req.runtime, max_attempts=req.max_attempts, audit=emit, api_key=key))


# ---------------------------------------------------------------- datapacks
@app.post("/datapacks/generate", response_model=JobRef, status_code=202)
def datapack_generate(req: DatapackGenerateRequest, svc: MineBrainService = Depends(service)) -> JobRef:
    if req.runtime:
        svc._runtime(True)
    return _start("datapack.generate", lambda emit: svc.generate_datapack(
        req.edition, req.version, req.spec, runtime=req.runtime, entry=req.entry,
        expectations=_criteria(req.expectations)))


@app.post("/datapacks/validate", response_model=JobRef, status_code=202)
def datapack_validate(req: DatapackValidateRequest, svc: MineBrainService = Depends(service)) -> JobRef:
    if req.runtime:
        svc._runtime(True)
    return _start("datapack.validate", lambda emit: svc.validate_datapack(
        req.edition, req.version, req.zip_base64, runtime=req.runtime, entry=req.entry,
        expectations=_criteria(req.expectations)))


@app.post("/datapacks/migrate")
def datapack_migrate(req: MigrateRequest, svc: MineBrainService = Depends(service)):
    return svc.migrate_datapack(req.edition, req.source_version, req.target_version, req.zip_base64)


# ---------------------------------------------------------------- jobs, projects, status
@app.get("/jobs")
def list_jobs():
    return [j.to_json(with_result=False) for j in jobs.recent()]


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "no such job")
    return job.to_json()


@app.get("/jobs/{job_id}/events")
def job_events(job_id: str, after: int = Query(0, ge=0)):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "no such job")

    def stream():
        seen = after
        while True:
            events, finished = jobs.wait_events(job, seen)
            for event in events:
                seen += 1
                yield f"id: {seen}\ndata: {json.dumps(event, default=str)}\n\n"
            if finished and seen >= len(job.events):
                yield "event: end\ndata: {}\n\n"
                return
            if not events:
                yield ": keep-alive\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


@app.get("/projects")
def list_projects(svc: MineBrainService = Depends(service)):
    return svc.list_projects()


@app.post("/projects", status_code=201)
def create_project(req: ProjectRequest, svc: MineBrainService = Depends(service)):
    return svc.create_project(req.name)


@app.get("/projects/{name}")
def get_project(name: str, svc: MineBrainService = Depends(service)):
    return svc.project_memory(name)


@app.get("/evidence")
def list_evidence(svc: MineBrainService = Depends(service)):
    return svc.list_evidence()


@app.get("/evidence/{evidence_id}")
def get_evidence(evidence_id: str, svc: MineBrainService = Depends(service)):
    return svc.get_evidence(evidence_id)


AGENTS = [
    ("requirement", "LLM", "turns a request into measurable acceptance criteria"),
    ("version_intelligence", "code", "resolves edition and exact version; never assumes one"),
    ("research", "code", "retrieves syntax and ids from that version only"),
    ("generation", "LLM", "proposes commands as structured IR"),
    ("validation", "code", "gates G1-G5"),
    ("execution", "code", "runs commands in a disposable server (G6)"),
    ("behavioural_testing", "code", "checks the world before and after (G7)"),
    ("debugging", "LLM", "corrects a failed attempt, within a retry limit"),
    ("migration", "code", "carries datapacks between versions and reports what broke"),
    ("review", "code", "re-derives every claim from raw evidence (G8)"),
]


@app.get("/agents/status")
def agents_status(svc: MineBrainService = Depends(service)):
    active = [j.to_json(with_result=False) for j in jobs.recent() if j.status in ("queued", "running")]
    return {"agents": [{"name": n, "type": t, "responsibility": r} for n, t, r in AGENTS],
            "active_jobs": active, "runtime": svc.runtime_status(), "providers": list(PROVIDERS)}


_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
if _DIST.is_dir():
    app.mount("/ui", StaticFiles(directory=_DIST, html=True), name="ui")

    @app.get("/", include_in_schema=False)
    def home() -> RedirectResponse:
        return RedirectResponse("/ui/")
