"""Mandatory validation gates G1-G8 (spec section 10).

Gate results are produced only by deterministic harness code. Nothing an LLM
returns can mark a gate as passed: `GateReport` has no override, results are
immutable, and the final label is computed, never supplied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Gate(str, Enum):
    G1 = "G1_edition_version_resolved"
    G2 = "G2_authoritative_knowledge_retrieved"
    G3 = "G3_implementation_plan"
    G4 = "G4_static_syntax"
    G5 = "G5_registry_and_schema"
    G6 = "G6_runtime_execution"
    G7 = "G7_behavioural_acceptance"
    G8 = "G8_independent_review"


GATE_ORDER = list(Gate)


class GateStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"  # ran, but could not fully decide (needs a later gate)
    NOT_AVAILABLE = "not_available"  # capability missing (e.g. no runtime sandbox)
    NOT_RUN = "not_run"  # an earlier gate stopped the pipeline


class ResultLabel(str, Enum):
    VERIFIED = "verified"  # G1-G8 all passed, with runtime evidence
    STATIC_VALIDATION_ONLY = "static_validation_only"  # G1-G5 passed, runtime unavailable
    PARTIALLY_VALIDATED = "partially_validated"  # parsed, but some content needs runtime
    REJECTED = "rejected"  # a gate failed


@dataclass(frozen=True)
class GateResult:
    gate: Gate
    status: GateStatus
    summary: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {"gate": self.gate.value, "status": self.status.value,
                "summary": self.summary, "evidence": self.evidence}


class GateReport:
    def __init__(self) -> None:
        self._results: dict[Gate, GateResult] = {}

    def record(self, result: GateResult) -> GateResult:
        expected = GATE_ORDER[len(self._results)]
        if result.gate != expected:
            raise ValueError(f"gates run in order: expected {expected.name}, got {result.gate.name}")
        if self.stopped:
            raise ValueError("pipeline already stopped; later gates are NOT_RUN")
        self._results[result.gate] = result
        return result

    @property
    def stopped(self) -> bool:
        return any(r.status is GateStatus.FAILED for r in self._results.values())

    def finish(self) -> None:
        """Mark every remaining gate NOT_RUN (if stopped) so reports are complete."""
        for g in GATE_ORDER:
            if g not in self._results:
                self._results[g] = GateResult(g, GateStatus.NOT_RUN, "not run: an earlier gate failed"
                                              if self.stopped else "not run")

    def results(self) -> list[GateResult]:
        return [self._results[g] for g in GATE_ORDER if g in self._results]

    def status(self, gate: Gate) -> GateStatus:
        r = self._results.get(gate)
        return r.status if r else GateStatus.NOT_RUN

    @property
    def label(self) -> ResultLabel:
        s = self.status
        if self.stopped:
            return ResultLabel.REJECTED
        # Content that static checks could not decide (G5 inconclusive) counts
        # as resolved only when the engine itself ran every command (G6 passed).
        g5_ok = s(Gate.G5) is GateStatus.PASSED or (
            s(Gate.G5) is GateStatus.INCONCLUSIVE and s(Gate.G6) is GateStatus.PASSED)
        if g5_ok and all(s(g) is GateStatus.PASSED for g in GATE_ORDER if g is not Gate.G5):
            return ResultLabel.VERIFIED
        static = [Gate.G1, Gate.G2, Gate.G3, Gate.G4, Gate.G5]
        # "Static only" means nothing was executed. Something that ran but was
        # not behaviour-tested is partially validated.
        if s(Gate.G6) is not GateStatus.PASSED and all(s(g) is GateStatus.PASSED for g in static):
            return ResultLabel.STATIC_VALIDATION_ONLY
        return ResultLabel.PARTIALLY_VALIDATED

    def to_json(self) -> dict[str, Any]:
        return {"label": self.label.value, "gates": [r.to_json() for r in self.results()]}
