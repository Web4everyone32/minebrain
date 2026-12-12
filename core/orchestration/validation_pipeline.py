"""Deterministic validation pipeline: G1 -> G8 for user- or AI-supplied commands.

This is the path every command takes before MineBrain describes it as valid,
whether a person typed it or a generator produced it. LLM output enters only
as the `lines` input; gates are decided here, by code.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from engine.validators.java_static import JavaKnowledge, StaticValidation, validate
from harness.behavioural_tests.spec import BehaviourTest, TestResult, run_test, static_check_probes
from harness.gates.gates import Gate, GateReport, GateResult, GateStatus
from knowledge.store import KnowledgeNotAvailable, KnowledgeStore
from knowledge.versioning.models import Edition, SourceType, SupportState, VersionRef


class RuntimeSession(Protocol):
    backend: str

    def run(self, command: str) -> Any: ...
    def check(self, condition: str) -> bool | None: ...


class RuntimeProvider(Protocol):
    """Opens a fresh sandbox for one version. Absent -> G6/G7 are NOT_AVAILABLE."""

    def open(self, ref: VersionRef) -> AbstractContextManager[RuntimeSession]: ...


Reviewer = Callable[["PipelineResult", JavaKnowledge], GateResult]


@dataclass
class PipelineResult:
    target: str
    report: GateReport
    validations: list[StaticValidation] = field(default_factory=list)
    runtime: dict[str, Any] | None = None
    behaviour: list[TestResult] = field(default_factory=list)
    acceptance: list[BehaviourTest] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "target": self.target,
            **self.report.to_json(),
            "commands": [v.to_json() for v in self.validations],
            "runtime": self.runtime,
            "behaviour": [{"name": t.name, "status": t.status, "evidence": t.evidence} for t in self.behaviour],
        }


def resolve_knowledge(store: KnowledgeStore, edition: str, version: str, report: GateReport, *,
                      allow_test_fixtures: bool = False,
                      on_target: Callable[[str], None] = lambda ns: None) -> tuple[VersionRef, JavaKnowledge] | None:
    """Gates G1 and G2, shared by command and datapack validation.

    Records both gates on `report` and returns the target and its knowledge,
    or None if either gate failed.
    """
    # ---- G1: edition + exact version ------------------------------------
    try:
        ed = Edition.parse(edition)
        ref = VersionRef(ed, version)
    except ValueError as e:
        report.record(GateResult(Gate.G1, GateStatus.FAILED, str(e)))
        return None
    on_target(ref.namespace)
    if ed is Edition.BEDROCK:
        report.record(GateResult(Gate.G1, GateStatus.FAILED,
                                 "Bedrock Edition validation is not implemented yet (roadmap phase 7); "
                                 "Java knowledge is never used for Bedrock commands",
                                 {"edition": ed.value}))
        return None
    vk = store.version(ref)
    state = vk.support_state()
    if state is None or state.rank < SupportState.INGESTED.rank:
        report.record(GateResult(Gate.G1, GateStatus.FAILED,
                                 f"{ref} is not ingested (support state: {state.value if state else 'unknown'}). "
                                 f"Run: minebrain ingest java {ref.version}",
                                 {"namespace": ref.namespace}))
        return None
    report.record(GateResult(Gate.G1, GateStatus.PASSED, f"target resolved to {ref}",
                             {"namespace": ref.namespace, "support_state": state.value}))

    # ---- G2: authoritative knowledge for exactly this namespace ---------
    try:
        knowledge = JavaKnowledge.load(vk)
    except (KnowledgeNotAvailable, ValueError) as e:
        report.record(GateResult(Gate.G2, GateStatus.FAILED, f"knowledge unavailable: {e}"))
        return None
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
        return None
    if state.rank < SupportState.STATIC_VALIDATION_AVAILABLE.rank:
        report.record(GateResult(Gate.G2, GateStatus.FAILED,
                                 f"{ref} knowledge is ingested but has not passed its self-test",
                                 {"sources": sources}))
        return None
    if any(r.ref != ref for r in knowledge.records.values()):
        report.record(GateResult(Gate.G2, GateStatus.FAILED, "cross-version knowledge detected"))
        return None
    summary = "knowledge loaded from " + ", ".join(sorted({s["source_type"] for s in sources}))
    if non_auth:
        summary += " (TEST FIXTURES: not authoritative)"
    report.record(GateResult(Gate.G2, GateStatus.PASSED, summary, {"sources": sources}))
    return ref, knowledge



def run_validation(
    store: KnowledgeStore,
    edition: str,
    version: str,
    lines: list[str],
    *,
    context: str = "function",
    runtime: RuntimeProvider | None = None,
    acceptance: list[BehaviourTest] | None = None,
    reviewer: Reviewer | None = None,
    allow_test_fixtures: bool = False,
) -> PipelineResult:
    report = GateReport()
    result = PipelineResult(f"{edition}/{version}", report, acceptance=list(acceptance or []))

    def done() -> PipelineResult:
        report.finish()
        return result

    resolved = resolve_knowledge(store, edition, version, report, allow_test_fixtures=allow_test_fixtures,
                                 on_target=lambda ns: setattr(result, "target", ns))
    if resolved is None:
        return done()
    ref, knowledge = resolved

    # ---- G3: plan -------------------------------------------------------
    probe_problems = [p for t in result.acceptance for p in static_check_probes(t, knowledge)]
    if probe_problems:
        report.record(GateResult(Gate.G3, GateStatus.FAILED,
                                 "acceptance tests use probes this version does not support",
                                 {"problems": probe_problems}))
        return done()
    report.record(GateResult(Gate.G3, GateStatus.PASSED, "plan: validate supplied commands", {
        "steps": ["parse each line against the version's command tree",
                  "check registry ids, block states and tags",
                  "execute in a disposable sandbox server" if runtime else "runtime unavailable",
                  f"run {len(result.acceptance)} behavioural test(s)"],
        "line_count": len(lines), "context": context,
        "acceptance_tests": [t.to_json() for t in result.acceptance],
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
    else:
        bodies = [v.command for v in result.validations]
        with runtime.open(ref) as session:
            runs = [session.run(c) for c in bodies]
            result.runtime = {"backend": session.backend, "runs": [r.to_json() for r in runs]}
            statuses = [r.status for r in runs]
            if any(s in ("not_parsed", "refused", "unknown") for s in statuses):
                report.record(GateResult(Gate.G6, GateStatus.FAILED,
                                         "the engine rejected or could not run a command", result.runtime))
                return done()
            if any(s == "failed" for s in statuses):
                report.record(GateResult(Gate.G6, GateStatus.INCONCLUSIVE,
                                         "the engine accepted every command, but some had no effect in "
                                         "the empty test world", result.runtime))
            else:
                report.record(GateResult(Gate.G6, GateStatus.PASSED,
                                         f"engine ran {len(runs)} command(s) successfully "
                                         f"({session.backend} sandbox)", result.runtime))
            if not result.acceptance:
                report.record(GateResult(Gate.G7, GateStatus.NOT_AVAILABLE,
                                         "no behavioural acceptance tests supplied"))
            else:
                for test in result.acceptance:
                    result.behaviour.append(run_test(session, test, bodies))  # type: ignore[arg-type]
                failed = [t.name for t in result.behaviour if t.status != "passed"]
                ev = {"tests": [{"name": t.name, "status": t.status} for t in result.behaviour]}
                if failed:
                    report.record(GateResult(Gate.G7, GateStatus.FAILED,
                                             f"behaviour differs from the requirement: {', '.join(failed)}", ev))
                    return done()
                report.record(GateResult(Gate.G7, GateStatus.PASSED,
                                         f"{len(result.behaviour)} behavioural test(s) passed in the engine", ev))

    # ---- G8: independent review ----------------------------------------
    if reviewer is None:
        report.record(GateResult(Gate.G8, GateStatus.NOT_AVAILABLE, "no reviewer configured"))
    else:
        report.record(reviewer(result, knowledge))
    return done()
