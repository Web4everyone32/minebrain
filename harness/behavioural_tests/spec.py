"""Behavioural tests (G7): does the command do what was asked in the real engine?

A test is: setup commands -> `before` checks -> the commands under test ->
`after` checks. Checks are `execute if|unless ...` conditions evaluated by the
server, so the engine decides. Probe commands are validated statically against
the same version first; a probe the version does not support makes the test
unrunnable instead of silently passing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from engine.validators.java_static import JavaKnowledge, validate
from harness.execution.runtime import MinecraftRuntime


@dataclass(frozen=True)
class Check:
    condition: str  # e.g. "if block 0 -60 0 minecraft:stone"
    expect: bool = True
    description: str = ""

    @property
    def command(self) -> str:
        return f"execute {self.condition}"


@dataclass(frozen=True)
class Observation:
    """Recorded, never pass/fail: documents version-specific behaviour."""

    condition: str
    description: str


@dataclass
class BehaviourTest:
    name: str
    requirement: str
    setup: list[str] = field(default_factory=list)
    before: list[Check] = field(default_factory=list)
    after: list[Check] = field(default_factory=list)
    observe: list[Observation] = field(default_factory=list)

    def probes(self) -> list[str]:
        return [c.command for c in self.before + self.after] + [f"execute {o.condition}" for o in self.observe]

    def to_json(self) -> dict[str, Any]:
        return {"name": self.name, "requirement": self.requirement, "setup": self.setup,
                "before": [c.__dict__ for c in self.before], "after": [c.__dict__ for c in self.after],
                "observe": [o.__dict__ for o in self.observe]}


@dataclass
class TestResult:
    name: str
    status: str  # "passed" | "failed" | "error"
    evidence: dict[str, Any]


def static_check_probes(test: BehaviourTest, knowledge: JavaKnowledge) -> list[str]:
    problems = []
    for cmd in test.setup + test.probes():
        v = validate(knowledge, cmd)
        if not (v.syntax_ok and v.registry_ok):
            problems.append(f"{cmd!r}: {(v.syntax_errors + v.registry_errors + v.schema_errors)[:1]}")
    return problems


def run_test(rt: MinecraftRuntime, test: BehaviourTest, commands: list[str]) -> TestResult:
    ev: dict[str, Any] = {"requirement": test.requirement, "setup": [], "before": [], "action": [],
                          "after": [], "observations": []}
    for cmd in test.setup:
        r = rt.run(cmd)
        ev["setup"].append(r.to_json())
        # A setup command that changes nothing (e.g. filling air with air) is
        # reported by the engine as "failed"; that is fine. Only a command the
        # engine cannot run is an error. The `before` checks verify the state.
        if r.status not in ("succeeded", "failed"):
            return TestResult(test.name, "error", {**ev, "reason": f"setup command not runnable: {cmd}"})

    def evaluate(checks: list[Check], bucket: str) -> bool:
        ok = True
        for c in checks:
            got = rt.check(c.condition)
            ev[bucket].append({"condition": c.condition, "description": c.description,
                               "expected": c.expect, "actual": got})
            if got is None or got != c.expect:
                ok = False
        return ok

    if not evaluate(test.before, "before"):
        return TestResult(test.name, "error", {**ev, "reason": "preconditions did not hold"})
    for cmd in commands:
        ev["action"].append(rt.run(cmd).to_json())
    passed = evaluate(test.after, "after")
    for o in test.observe:
        ev["observations"].append({"condition": o.condition, "description": o.description,
                                   "holds": rt.check(o.condition)})
    return TestResult(test.name, "passed" if passed else "failed", ev)
