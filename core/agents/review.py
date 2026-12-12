"""Review Agent (G8): independently re-check every claim the earlier gates made.

The reviewer does not trust gate summaries. It re-derives each claim from the
raw evidence through a separate code path:

- re-validates every command against freshly loaded knowledge for the target;
- confirms every G6 claim from the per-command engine scores;
- confirms every G7 claim from each recorded check's expected vs actual value;
- rejects any "passed" gate that has nothing behind it.

An optional LLM reviewer may add *findings* (e.g. "the command does more than
was asked"), but it can only move the verdict towards rejection, never approve.
"""

from __future__ import annotations

from typing import Any, Callable

from engine.validators.java_static import JavaKnowledge, validate
from harness.execution.runtime import ran_function
from harness.gates.gates import Gate, GateResult, GateStatus

LlmCritic = Callable[[dict[str, Any]], list[str]]


def deterministic_reviewer(llm_critic: LlmCritic | None = None):
    def review(result, knowledge: JavaKnowledge) -> GateResult:
        issues: list[str] = []
        report = result.report
        status = report.status

        # 1. Static claims, re-derived.
        for i, v in enumerate(result.validations, 1):
            again = validate(knowledge, v.command)
            if again.syntax_ok != v.syntax_ok or again.registry_ok != v.registry_ok:
                issues.append(f"line {i}: static result does not reproduce")
        if status(Gate.G4) is GateStatus.PASSED and not all(v.syntax_ok for v in result.validations):
            issues.append("G4 claims pass but a line fails syntax")

        # 2. Runtime claims, from the engine's own scores.
        if status(Gate.G6) is GateStatus.PASSED:
            runs = (result.runtime or {}).get("runs", [])
            if len(runs) != len(result.validations):
                issues.append("G6: number of engine runs does not match the commands")
            for r in runs:
                scored = isinstance(r.get("score"), int) and r["score"] >= 1
                function_ran = r.get("score") is None and ran_function(r.get("command", ""), r.get("feedback", []))
                if r.get("status") != "succeeded" or not (scored or function_ran):
                    issues.append(f"G6: no engine evidence of success for {r.get('command')!r}")

        # 3. Behaviour claims, from expected vs actual per check.
        if status(Gate.G7) is GateStatus.PASSED:
            if not result.behaviour:
                issues.append("G7 claims pass without any test results")
            for t in result.behaviour:
                checks = t.evidence.get("after", [])
                if t.status != "passed" or not checks:
                    issues.append(f"G7: test {t.name} has no passing evidence")
                for c in checks:
                    if c.get("actual") is not c.get("expected"):
                        issues.append(f"G7: {t.name}: '{c.get('description')}' expected "
                                      f"{c.get('expected')} but engine said {c.get('actual')}")

        # 4. Every pass must carry evidence or a concrete summary.
        for r in report.results():
            if r.status is GateStatus.PASSED and not r.summary:
                issues.append(f"{r.gate.name} passed with no summary")

        findings: list[str] = []
        if llm_critic is not None and not issues:
            try:
                findings = list(llm_critic(result.to_json()))[:20]
            except Exception as e:  # a failing critic must not approve anything
                issues.append(f"LLM critic failed: {e}")
        if issues or findings:
            return GateResult(Gate.G8, GateStatus.FAILED, "review rejected the result",
                              {"issues": issues, "llm_findings": findings})
        return GateResult(Gate.G8, GateStatus.PASSED,
                          "independent re-check reproduced every gate claim from raw evidence",
                          {"rechecked_lines": len(result.validations),
                           "rechecked_runs": len((result.runtime or {}).get("runs", [])),
                           "rechecked_tests": len(result.behaviour),
                           "llm_critic": llm_critic is not None})
    return review
