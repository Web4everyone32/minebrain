"""MineBrain REST API (phase 1 subset).

Implemented: GET /versions, GET /versions/{edition}/{version}, POST /commands/validate.
The remaining endpoints in the spec are tracked in BACKLOG.md and are not
registered, so clients get 404 rather than a fake response.

Run: uvicorn apps.api.main:app
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from core.orchestration.validation_pipeline import run_validation
from knowledge.ingestion.java_server import load_manifest
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import Edition, VersionRef

app = FastAPI(title="MineBrain", version="0.1.0")


def get_store() -> KnowledgeStore:
    return KnowledgeStore()


class VersionSummary(BaseModel):
    namespace: str
    edition: str
    version: str
    support_state: str | None
    knowledge: list[str]


class VersionDetail(VersionSummary):
    records: list[dict[str, Any]]
    manifest: dict[str, Any] | None = None


class ValidateRequest(BaseModel):
    edition: str = Field(description="'java' or 'bedrock' - never inferred")
    version: str = Field(description="exact version id, e.g. '26.4'")
    commands: list[str] = Field(min_length=1, max_length=500)
    context: Literal["function", "chat"] = "function"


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
def get_version(edition: str, version: str) -> VersionDetail:
    try:
        ref = VersionRef(Edition.parse(edition), version)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    store = get_store()
    vk = store.version(ref)
    manifest_entry = None
    if ref.edition is Edition.JAVA and store.cache_path("java_version_manifest_v2.json").exists():
        try:
            e = load_manifest(store, refresh=False).get(ref.version)
            manifest_entry = {"type": e.type, "releaseTime": e.release_time, "url": e.url}
        except LookupError:
            manifest_entry = None
    if not vk.kinds() and manifest_entry is None:
        raise HTTPException(404, f"{ref} is unknown")
    st = vk.support_state()
    return VersionDetail(namespace=ref.namespace, edition=ref.edition.value, version=ref.version,
                         support_state=st.value if st else None, knowledge=vk.kinds(),
                         records=[vk.record(k).to_json() for k in vk.kinds()], manifest=manifest_entry)


@app.post("/commands/validate", response_model=ValidateResponse)
def validate_commands(req: ValidateRequest) -> ValidateResponse:
    res = run_validation(get_store(), req.edition, req.version, req.commands, context=req.context)
    return ValidateResponse(**res.to_json())
