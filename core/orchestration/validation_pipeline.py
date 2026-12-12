"""Deterministic validation pipeline: G1 -> G8 for user- or AI-supplied commands.

This is the path every command takes before MineBrain describes it as valid,
whether a person typed it or a generator produced it. LLM output enters only
as the `lines` input; gates are decided here, by code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from engine.validators.java_static import JavaKnowledge, StaticValidation, validate
from harness.gates.gates import Gate, GateReport, GateResult, GateStatus
from knowledge.store import KnowledgeNotAvailable, KnowledgeStore
from knowledge.versioning.models import Edition, SourceType, SupportState, VersionRef


class RuntimeBackend(Protocol):
    """Implemented by the Phase 3 sandbox. Absent -> G6/G7 are NOT_AVAILABLE."""

    def execute(self, ref: VersionRef, lines: list[str]) -> dict[str, Any]: ...


@dataclass
class PipelineResult:
    target: str
    report: GateReport
    validations: list[StaticValidation] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "target": self.target,
            **self.report.to_json(),
            "commands": [v.to_json() for v in self.validations],
        }


def run_validation(
    store: KnowledgeStore,
    edition: str,
    version: str,
    lines: list[str],
    *,
    context: str = "function",
    runtime: RuntimeBackend | None = None,
    allow_test_fixtures: bool = False,
) -> PipelineResult:
    report = GateReport()
    target = f"{edition}/{version}"
    result = PipelineResult(target, report)

    def done() -> PipelineResult:
        report.finish()
        return result

    # ---- G1: edition + exact version ------------------------------------
    try:
        ed = Edition.parse(edition)
        ref = VersionRef(ed, version)
    except ValueError as e:
        report.record(GateResult(Gate.G1, GateStatus.FAILED, str(e)))
        return done()
    result.target = ref.namespace
    if ed is Edition.BEDROCK:
        report.record(GateResult(Gate.G1, GateStatus.FAILED,
                                 "Bedrock Edition validation is not implemented yet (roadmap phase 7); "
                                 "Java knowledge is never used for Bedrock commands",
                                 {"edition": ed.value}))
        return done()
    vk = store.version(ref)
    state = vk.support_state()
    if state is None or state.rank < SupportState.INGESTED.rank:
        report.record(GateResult(Gate.G1, GateStatus.FAILED,
                                 f"{ref} is not ingested (support state: {state.value if state else 'unknown'}). "
                                 f"Run: minebrain ingest java {ref.version}",
                                 {"namespace": ref.namespace}))
        return done()
    report.record(GateResult(Gate.G1, GateStatus.PASSED, f"target resolved to {ref}",
                             {"namespace": ref.namespace, "support_state": state.value}))

    # ---- G2: authoritative knowledge for exactly this namespace ---------
    try:
        knowledge = JavaKnowledge.load(vk)
    except (KnowledgeNotAvailable, ValueError) as e:
        report.record(GateResult(Gate.G2, GateStatus.FAILED, f"knowledge unavailable: {e}"))
        return done()
    sources = [
        {"kind": k, "source_url": r.source_url, "source_type": r.source_type.value,
         "content_hash": r.content_hash, "retrieved_at": r.retrieved_at,
         "authoritative": r.authoritative}
        for k, r in knowledge.records.items()
    ]
    non_auth = [s for s in sources if not s["authoritative"]]
    fixtures_ok = allow_test_fixtures and all(s["source_type"] == SourceType.TEST_FIXTURE.value for s in non_auth)
    if non_auth and not fixtures_ok:
        report.record(GateResult(Gate.G2, GateStatus.FAILED,
                                 "knowledge for this namespace is not from an authoritative source",
                                 {"sources": sources}))
        return done()
    if state.rank < SupportState.STATIC_VALIDATION_AVAILABLE.rank:
        report.record(GateResult(Gate.G2, GateStatus.FAILED,
                                 f"{ref} knowledge is ingested but has not passed its self-test",
                                 {"sources": sources}))
        return done()
    if any(r.ref != ref for r in knowledge.records.values()):
        report.record(GateResult(Gate.G2, GateStatus.FAILED, "cross-version knowledge detected"))
        return done()
    summary = "knowledge loaded from " + ", ".join(sorted({s["source_type"] for s in sources}))
    if non_auth:
        summary += " (TEST FIXTURES: not authoritative)"
    report.record(GateResult(Gate.G2, GateStatus.PASSED, summary, {"sources": sources}))

    # ---- G3: plan -------------------------------------------------------
    report.record(GateResult(Gate.G3, GateStatus.PASSED, "plan: validate supplied commands", {
        "steps": ["parse each line against the version's command tree",
                  "check registry ids, block states and tags",
                  "execute in sandbox if a runtime is available"],
        "line_count": len(lines), "context": context,
    }))

    # ---- G4: syntax -----------------------------------------------------
    if not lines:
        report.record(GateResult(Gate.G4, GateStatus.FAILED, "no commands supplied"))
        return done()
    result.validations = [validate(knowledge, ln, context=context) for ln in lines]
    bad = [(i + 1, v.syntax_errors) for i, v in enumerate(result.validations) if not v.syntax_ok]
    if bad:
        report.record(GateResult(Gate.G4, GateStatus.FAILED, f"{len(bad)} of {len(lines)} lines fail syntax",
                                 {"failures": [{"line": n, "errors": e} for n, e in bad]}))
        return done()
    report.record(GateResult(Gate.G4, GateStatus.PASSED,
                             f"{len(lines)} line(s) parse against {ref} command tree"))

    # ---- G5: registries and schemas ------------------------------------
    reg_errors = [{"line": i + 1, "errors": v.registry_errors + v.schema_errors}
                  for i, v in enumerate(result.validations) if v.registry_errors or v.schema_errors]
    unverified = [{"line": i + 1, "items": v.unverified}
                  for i, v in enumerate(result.validations) if v.unverified]
    checked = sum(len(v.registry_checks) for v in result.validations)
    if reg_errors:
        report.record(GateResult(Gate.G5, GateStatus.FAILED, "registry/schema errors", {"failures": reg_errors}))
        return done()
    if unverified:
        report.record(GateResult(Gate.G5, GateStatus.INCONCLUSIVE,
                                 "some argument content cannot be checked statically; runtime validation needed",
                                 {"unverified": unverified, "registry_checks": checked}))
    else:
        report.record(GateResult(Gate.G5, GateStatus.PASSED, f"{checked} registry reference(s) found",
                                 {"registry_checks": checked}))

    # ---- G6/G7: runtime -------------------------------------------------
    if runtime is None:
        report.record(GateResult(Gate.G6, GateStatus.NOT_AVAILABLE,
                                 "no runtime sandbox configured; result is static validation only"))
        report.record(GateResult(Gate.G7, GateStatus.NOT_AVAILABLE,
                                 "behavioural tests need the runtime sandbox"))
    else:  # pragma: no cover - Phase 3
        raise NotImplementedError("runtime backends arrive in phase 3")

    # ---- G8: independent review of the evidence ------------------------
    issues = []
    for r in report.results():
        if r.status is GateStatus.PASSED and not (r.evidence or r.summary):
            issues.append(f"{r.gate.name} passed without evidence")
    if issues:
        report.record(GateResult(Gate.G8, GateStatus.FAILED, "review found unsupported claims", {"issues": issues}))
    else:
        report.record(GateResult(Gate.G8, GateStatus.PASSED,
                                 "evidence is consistent with the computed label "
                                 "(runtime claims: none)"))
    return done()
