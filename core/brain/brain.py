"""Central AI brain: a small, explicit state machine around the agents.

    RESOLVE -> REQUIREMENTS -> RESEARCH -> GENERATE -> VALIDATE --pass--> REPORT
                                              ^            |
                                              +- DEBUG <---+ (bounded retries)

The brain coordinates; it never decides validity. Every attempt goes through
`run_validation` (gates G1-G8), and the reported label is the pipeline's.
Budgets (LLM calls, tokens, attempts, wall time) are hard limits.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from core.agents import llm_agents
from core.agents.review import deterministic_reviewer
from core.memory.project_memory import ProjectMemory
from core.orchestration.validation_pipeline import PipelineResult, RuntimeProvider, run_validation
from core.providers.base import BudgetExceeded, LLMProvider, ProviderError, TokenBudget
from engine.validators.java_static import JavaKnowledge
from harness.gates.gates import Gate, GateStatus
from knowledge.retrieval.commands import retrieve
from knowledge.store import KnowledgeNotAvailable, KnowledgeStore
from knowledge.versioning.models import Edition, VersionRef, utcnow


@dataclass
class BrainConfig:
    max_attempts: int = 3
    max_seconds: float = 900.0
    budget: TokenBudget = field(default_factory=TokenBudget)


@dataclass
class BrainReport:
    run_id: str
    status: str  # final label, or "clarification_needed" / "error"
    target: str | None
    request: str
    commands: list[str] = field(default_factory=list)
    attempts: list[dict[str, Any]] = field(default_factory=list)
    requirement: dict[str, Any] | None = None
    context_sources: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)
    budget: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0
    final: dict[str, Any] | None = None

    def to_json(self) -> dict[str, Any]:
        return self.__dict__.copy()


def feedback_from(result: PipelineResult) -> str:
    """Turn gate failures into concrete, factual feedback for the debugger."""
    lines: list[str] = []
    for i, v in enumerate(result.validations, 1):
        for e in v.syntax_errors + v.registry_errors + v.schema_errors:
            lines.append(f"line {i} `{v.command}`: {e}")
    for r in (result.runtime or {}).get("runs", []):
        if r["status"] != "succeeded":
            lines.append(f"engine {r['status']} for `{r['command']}`: {' | '.join(r['feedback'][:3])}")
    for t in result.behaviour:
        for c in t.evidence.get("after", []):
            if c.get("actual") != c.get("expected"):
                lines.append(f"behaviour test '{t.name}': expected {c['description']} "
                             f"(engine check `{c['condition']}` returned {c['actual']})")
        if t.evidence.get("reason"):
            lines.append(f"behaviour test '{t.name}' error: {t.evidence['reason']}")
    for g in result.report.results():
        if g.status is GateStatus.FAILED and not lines:
            lines.append(f"{g.gate.name}: {g.summary}")
    return "\n".join(lines[:40])


class Brain:
    def __init__(self, store: KnowledgeStore, provider: LLMProvider, *, runtime: RuntimeProvider | None = None,
                 config: BrainConfig | None = None, audit: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.store, self.provider, self.runtime = store, provider, runtime
        self.config = config or BrainConfig()
        self._listener = audit

    def _audit(self, event: dict[str, Any]) -> None:
        """Every event goes to the audit log on disk; a listener (job progress) is extra."""
        self._file_audit(event)
        if self._listener:
            self._listener(event)

    def _file_audit(self, event: dict[str, Any]) -> None:
        d = self.store.root / "audit"
        d.mkdir(parents=True, exist_ok=True)
        with (d / f"{utcnow()[:10]}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, default=str) + "\n")

    def run(self, request: str, *, edition: str | None, version: str | None,
            project: str | None = None, behaviour: bool = True) -> BrainReport:
        cfg = self.config
        start = time.monotonic()
        report = BrainReport(run_id=uuid.uuid4().hex[:12], status="error", target=None, request=request)

        def event(stage: str, **data: Any) -> None:
            self._audit({"run": report.run_id, "at": utcnow(), "stage": stage, **data})

        def finish(status: str, message: str = "") -> BrainReport:
            report.status, report.message = status, message
            report.budget = cfg.budget.to_json()
            report.seconds = round(time.monotonic() - start, 2)
            event("finish", status=status, message=message)
            return report

        event("start", request=request[:500], edition=edition, version=version, project=project)

        # RESOLVE: never assume edition or version.
        if not edition or not version:
            return finish("clarification_needed",
                          "Name the edition (java or bedrock) and the exact version, e.g. java 26.4.")
        try:
            ref = VersionRef(Edition.parse(edition), version)
        except ValueError as e:
            return finish("clarification_needed", str(e))
        report.target = ref.namespace
        if ref.edition is not Edition.JAVA:
            return finish("rejected", "Bedrock Edition generation is not implemented yet (phase 7).")
        try:
            knowledge = JavaKnowledge.load(self.store.version(ref))
        except (KnowledgeNotAvailable, ValueError) as e:
            return finish("rejected", f"{ref} has no validated knowledge: {e}. "
                          f"Run: minebrain ingest java {ref.version} --allow-download")
        memory = ProjectMemory(self.store, project) if project else None

        try:
            # REQUIREMENTS
            requirement = llm_agents.analyse_requirement(self.provider, cfg.budget, request, ref, report.trace)
            report.requirement = {"summary": requirement.summary, "tests": [t.to_json() for t in requirement.tests],
                                  "rejected_criteria": requirement.rejected_criteria}
            event("requirements", summary=requirement.summary, tests=len(requirement.tests))
            if requirement.clarification_needed:
                return finish("clarification_needed", requirement.clarification_needed)

            # RESEARCH: this namespace only.
            ctx = retrieve(ref.namespace, knowledge.tree, knowledge.registries, request)
            if requirement.tests:  # probes need execute/if forms
                ctx = retrieve(ref.namespace, knowledge.tree, knowledge.registries, request + " " +
                               " ".join(t.name for t in requirement.tests))
            report.context_sources = [{"kind": k, "source_url": r.source_url, "content_hash": r.content_hash}
                                      for k, r in knowledge.records.items()]
            event("research", commands=list(ctx.commands))
            mem = memory.examples_for(ref.namespace) if memory else ""

            commands: list[str] | None = None
            fb: str | None = None
            result: PipelineResult | None = None
            for attempt in range(1, cfg.max_attempts + 1):
                if time.monotonic() - start > cfg.max_seconds:
                    return finish("rejected", "time budget exhausted")
                # GENERATE / DEBUG
                try:
                    commands, data = llm_agents.generate(self.provider, cfg.budget, ref, request, requirement,
                                                         ctx.render(), mem, fb, commands, report.trace)
                except ProviderError as e:
                    report.attempts.append({"attempt": attempt, "error": str(e)})
                    fb = f"Your output could not be used: {e}"
                    continue
                # VALIDATE (gates decide)
                result = run_validation(self.store, ref.edition.value, ref.version, commands,
                                        runtime=self.runtime,
                                        acceptance=requirement.tests if behaviour else [],
                                        reviewer=deterministic_reviewer())
                label = result.report.label.value
                report.attempts.append({"attempt": attempt, "commands": commands, "label": label,
                                        "gates": [g.to_json() | {"evidence": None} for g in result.report.results()],
                                        "explanation": data.get("explanation", "")})
                event("validate", attempt=attempt, label=label, commands=commands)
                if memory:
                    memory.record_result(ref.namespace, request, commands, label,
                                         {"run": report.run_id, "attempt": attempt})
                if not result.report.stopped:
                    break  # nothing failed: verified, static-only or partial - report as labelled
                fb = feedback_from(result)
            if result is None or commands is None:
                return finish("rejected", "no usable output from the generator")
            report.commands = commands
            report.final = result.to_json()
            label = result.report.label.value
            msg = {
                "verified": "Every gate passed, including execution and behaviour tests in the real engine.",
                "static_validation_only": "Syntax and registries are valid for this version; "
                                          "not executed (no runtime sandbox).",
                "partially_validated": "Parsed for this version, but some parts need runtime validation, or "
                                       "no behavioural test covered the requirement.",
                "rejected": f"Still failing after {len(report.attempts)} attempt(s); see the last gate report.",
            }[label]
            if label != "verified" and result.report.status(Gate.G7) is GateStatus.NOT_AVAILABLE \
                    and self.runtime is not None:
                msg += " No acceptance test could be derived from the request."
            return finish(label, msg)
        except BudgetExceeded as e:
            return finish("rejected", f"budget exhausted: {e}")
        except ProviderError as e:
            return finish("error", f"AI provider error: {e}")
