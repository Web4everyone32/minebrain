"""Real-engine tests: start disposable vanilla servers. Opt-in (slow, ~15 s per server).

    MINEBRAIN_RUNTIME_TESTS=1 python -m pytest tests/integration

Needs the version ingested, its jar cached, and the EULA accepted (`minebrain eula accept`).
Expected outcomes were observed on 2026-12-12 and are version-specific on purpose.
"""

from __future__ import annotations

import os

import pytest

from core.agents.review import deterministic_reviewer
from core.orchestration.validation_pipeline import run_validation
from harness.behavioural_tests.library import biome_change_test
from harness.execution.runtime import SandboxRuntimeBackend
from harness.gates.gates import Gate, GateStatus, ResultLabel
from harness.sandbox.server import eula_accepted
from knowledge.store import KnowledgeStore

store = KnowledgeStore()
pytestmark = pytest.mark.skipif(
    os.environ.get("MINEBRAIN_RUNTIME_TESTS") != "1" or not eula_accepted(store),
    reason="runtime tests are opt-in (MINEBRAIN_RUNTIME_TESTS=1) and need the EULA accepted",
)


@pytest.fixture(scope="module")
def runtime():
    return SandboxRuntimeBackend(store, backend=os.environ.get("MINEBRAIN_SANDBOX_BACKEND", "auto"))


def _validate(version, cmds, runtime):
    return run_validation(store, "java", version, cmds, runtime=runtime,
                          acceptance=[biome_change_test(5, -50, 5, "minecraft:desert")],
                          reviewer=deterministic_reviewer())


def test_26_4_single_position_biome_change_is_verified(runtime):
    res = _validate("26.4", ["fillbiome 5 -50 5 5 -50 5 minecraft:desert"], runtime)
    assert res.report.label is ResultLabel.VERIFIED, res.to_json()["gates"]


def test_26_4_too_wide_fill_fails_behaviour(runtime):
    res = _validate("26.4", ["fillbiome 0 -54 0 10 -46 10 minecraft:desert"], runtime)
    assert res.report.status(Gate.G6) is GateStatus.PASSED
    assert res.report.status(Gate.G7) is GateStatus.FAILED


def test_1_21_4_same_command_does_not_meet_requirement(runtime):
    """Observed 2026-12-12: in 1.21.4 `execute if biome` at the target reads a
    different 4x4x4 cell than `fillbiome` wrote, so the requirement is not met."""
    res = _validate("1.21.4", ["fillbiome 5 -50 5 5 -50 5 minecraft:desert"], runtime)
    assert res.report.status(Gate.G7) is GateStatus.FAILED


def test_engine_is_final_authority_on_unverified_arguments(runtime):
    ok = run_validation(store, "java", "26.4", ["gamemode creative"], runtime=runtime)
    bad = run_validation(store, "java", "26.4", ["gamemode banana"], runtime=runtime)
    assert ok.report.status(Gate.G5) is GateStatus.INCONCLUSIVE
    assert bad.report.status(Gate.G6) is GateStatus.FAILED
