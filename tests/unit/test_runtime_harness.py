"""Harness logic with a scripted runtime (no server). Real-engine runs: tests/integration."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from core.agents.review import deterministic_reviewer
from core.orchestration.validation_pipeline import run_validation
from core.policies.commands import check_runtime_command
from harness.behavioural_tests.spec import BehaviourTest, Check, run_test
from harness.execution.runtime import CommandRun
from harness.gates.gates import Gate, GateReport, GateResult, GateStatus, ResultLabel


class FakeSession:
    """Scripted engine: a dict of world facts changed by 'set' commands."""

    backend = "fake"

    def __init__(self, facts=None, unparsable=(), no_effect=()):
        self.facts = dict(facts or {})
        self.unparsable, self.no_effect = set(unparsable), set(no_effect)
        self.log = []

    def run(self, command):
        self.log.append(command)
        if check_runtime_command(command):
            return CommandRun(command, "refused", ["policy"])
        if command in self.unparsable:
            return CommandRun(command, "not_parsed", ["Incorrect argument"], -1)
        if command in self.no_effect:
            return CommandRun(command, "failed", ["No entity was found"], 0)
        if command.startswith("setblock 0 0 0 "):
            for k in [k for k in self.facts if k.startswith("block 0 0 0 ")]:
                self.facts[k] = False
            self.facts["block 0 0 0 " + command.split()[-1]] = True
        return CommandRun(command, "succeeded", ["ok"], 1)

    def check(self, condition):
        return self.facts.get(condition.split(" ", 1)[1])


class FakeProvider:
    def __init__(self, session):
        self.session = session

    @contextmanager
    def open(self, ref):
        yield self.session


X = "if block 0 0 0 minecraft:stone"
TEST = BehaviourTest("t", "place stone at origin", setup=["setblock 0 0 0 minecraft:air"], before=[Check(X, False)], after=[Check(X, True, "stone placed")])
START = {"block 0 0 0 minecraft:stone": False}


def _run(store, lines, session, acceptance=(TEST,)):
    return run_validation(store, "java", "fixture-new", lines, runtime=FakeProvider(session),
                          acceptance=list(acceptance), reviewer=deterministic_reviewer(),
                          allow_test_fixtures=True)


def test_full_pass_is_verified(store):
    res = _run(store, ["setblock 0 0 0 minecraft:stone"], FakeSession(START))
    assert res.report.label is ResultLabel.VERIFIED, res.to_json()["gates"]


def test_valid_syntax_wrong_behaviour_fails_g7(store):
    res = _run(store, ["setblock 0 0 0 minecraft:oak_log"], FakeSession(START))
    assert res.report.status(Gate.G7) is GateStatus.FAILED
    assert res.report.label is ResultLabel.REJECTED


def test_engine_rejection_fails_g6(store):
    res = _run(store, ["gamemode banana"], FakeSession(START, unparsable={"gamemode banana"}))
    assert res.report.status(Gate.G5) is GateStatus.INCONCLUSIVE
    assert res.report.status(Gate.G6) is GateStatus.FAILED


def test_engine_resolves_static_inconclusive(store):
    res = _run(store, ["gamemode creative", "setblock 0 0 0 minecraft:stone"], FakeSession(START))
    assert res.report.status(Gate.G5) is GateStatus.INCONCLUSIVE
    assert res.report.label is ResultLabel.VERIFIED


def test_no_effect_in_test_world_is_inconclusive(store):
    res = _run(store, ["kill @e[type=minecraft:pig]", "setblock 0 0 0 minecraft:stone"], FakeSession(
        START, no_effect={"kill @e[type=minecraft:pig]"}))
    assert res.report.status(Gate.G6) is GateStatus.INCONCLUSIVE
    assert res.report.label is not ResultLabel.VERIFIED


def test_unsupported_probe_fails_planning(store):
    bad = BehaviourTest("b", "r", after=[Check("if biome 0 0 0 minecraft:plains")])  # no `if biome` in fixture
    res = _run(store, ["kill"], FakeSession(), acceptance=[bad])
    assert res.report.status(Gate.G3) is GateStatus.FAILED


def test_failed_precondition_is_error_not_pass():
    s = FakeSession({"block 0 0 0 minecraft:stone": True})
    no_setup = BehaviourTest("t", "r", before=[Check(X, False)], after=[Check(X, True)])
    assert run_test(s, no_setup, ["setblock 0 0 0 minecraft:stone"]).status == "error"


@pytest.mark.parametrize("cmd", ["stop", "/op Steve", "execute as @a run stop",
                                 "execute if entity @s run execute run ban x", "kill\nstop"])
def test_runtime_policy_refuses(cmd):
    assert check_runtime_command(cmd)


def test_reviewer_catches_forged_runtime_evidence(store):
    res = _run(store, ["setblock 0 0 0 minecraft:stone"], FakeSession(START))
    res.runtime["runs"][0]["score"] = 0  # tamper after the fact
    verdict = deterministic_reviewer()(res, __import__("engine.validators.java_static", fromlist=["x"])
                                       .JavaKnowledge.load(store.version(__import__("tests.conftest", fromlist=["x"]).NEW)))
    assert verdict.status is GateStatus.FAILED


def test_llm_critic_can_only_reject(store):
    res = _run(store, ["setblock 0 0 0 minecraft:stone"], FakeSession(START))
    from engine.validators.java_static import JavaKnowledge
    from tests.conftest import NEW
    k = JavaKnowledge.load(store.version(NEW))
    assert deterministic_reviewer(lambda r: ["does more than asked"])(res, k).status is GateStatus.FAILED
    assert deterministic_reviewer(lambda r: [])(res, k).status is GateStatus.PASSED
    def boom(r):
        raise RuntimeError("provider down")
    assert deterministic_reviewer(boom)(res, k).status is GateStatus.FAILED


def test_label_needs_g6_to_resolve_inconclusive():
    rep = GateReport()
    for g in Gate:
        st = GateStatus.INCONCLUSIVE if g is Gate.G5 else GateStatus.PASSED
        rep.record(GateResult(g, st, "x"))
    assert rep.label is ResultLabel.VERIFIED
    rep = GateReport()
    for g in Gate:
        st = {Gate.G5: GateStatus.INCONCLUSIVE, Gate.G6: GateStatus.NOT_AVAILABLE}.get(g, GateStatus.PASSED)
        rep.record(GateResult(g, st, "x"))
    assert rep.label is ResultLabel.PARTIALLY_VALIDATED
