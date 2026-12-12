from __future__ import annotations

import pytest

from core.orchestration.validation_pipeline import run_validation
from harness.gates.gates import Gate, GateReport, GateResult, GateStatus, ResultLabel
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import SupportState


def _status(res, gate):
    return res.report.status(gate)


def test_valid_command_is_static_validation_only_never_verified(store):
    res = run_validation(store, "java", "fixture-new", ["give @a diamond 2"], allow_test_fixtures=True)
    assert res.report.label is ResultLabel.STATIC_VALIDATION_ONLY
    assert _status(res, Gate.G6) is GateStatus.NOT_AVAILABLE
    assert _status(res, Gate.G7) is GateStatus.NOT_AVAILABLE
    assert _status(res, Gate.G8) is GateStatus.NOT_AVAILABLE  # no reviewer yet: no claim
    assert "TEST FIXTURES" in res.report.results()[1].summary


def test_fixtures_are_refused_without_explicit_test_flag(store):
    res = run_validation(store, "java", "fixture-new", ["kill"])
    assert _status(res, Gate.G2) is GateStatus.FAILED
    assert res.report.label is ResultLabel.REJECTED
    assert _status(res, Gate.G4) is GateStatus.NOT_RUN


def test_bedrock_is_rejected_not_routed_to_java(store):
    res = run_validation(store, "bedrock", "1.21.0", ["testfor @a"], allow_test_fixtures=True)
    assert _status(res, Gate.G1) is GateStatus.FAILED
    assert "Bedrock" in res.report.results()[0].summary


def test_unknown_or_aliased_versions_fail_g1(store):
    for v in ("9.99", "latest"):
        res = run_validation(store, "java", v, ["kill"], allow_test_fixtures=True)
        assert _status(res, Gate.G1) is GateStatus.FAILED


def test_syntax_failure_stops_at_g4(store):
    res = run_validation(store, "java", "fixture-old", ["fillbiome 0 0 0 1 1 1 plains"], allow_test_fixtures=True)
    assert _status(res, Gate.G4) is GateStatus.FAILED
    assert _status(res, Gate.G5) is GateStatus.NOT_RUN
    assert res.report.label is ResultLabel.REJECTED


def test_registry_failure_is_g5(store):
    res = run_validation(store, "java", "fixture-new", ["summon minecraft:creeper"], allow_test_fixtures=True)
    assert _status(res, Gate.G4) is GateStatus.PASSED
    assert _status(res, Gate.G5) is GateStatus.FAILED


def test_unverifiable_content_is_partial(store):
    res = run_validation(store, "java", "fixture-new", ["gamemode creative"], allow_test_fixtures=True)
    assert _status(res, Gate.G5) is GateStatus.INCONCLUSIVE
    assert res.report.label is ResultLabel.PARTIALLY_VALIDATED


def test_ingested_but_untested_namespace_is_refused(tmp_path):
    from tests.conftest import NEW, load_fixture
    from knowledge.ingestion.java_server import put_payload
    from knowledge.versioning.models import SourceType, VerificationStatus
    s = KnowledgeStore(tmp_path)
    vk = s.version(NEW)
    vk.advance(SupportState.DISCOVERED, {"t": 1})
    put_payload(vk, "commands_tree", load_fixture("commands_fixture_new.json"), source_url="x",
                source_type=SourceType.TEST_FIXTURE, verification=VerificationStatus.UNVERIFIED)
    vk.advance(SupportState.INGESTED, {"t": 1})
    res = run_validation(s, "java", "fixture-new", ["kill"], allow_test_fixtures=True)
    assert _status(res, Gate.G2) is GateStatus.FAILED
    assert "self-test" in res.report.results()[1].summary


def test_gate_report_enforces_order_and_has_no_override():
    rep = GateReport()
    with pytest.raises(ValueError):
        rep.record(GateResult(Gate.G2, GateStatus.PASSED, "skip G1"))
    rep.record(GateResult(Gate.G1, GateStatus.FAILED, "x"))
    with pytest.raises(ValueError):
        rep.record(GateResult(Gate.G2, GateStatus.PASSED, "after failure"))
    rep.finish()
    assert rep.label is ResultLabel.REJECTED
    assert not hasattr(rep, "override")


def test_all_gates_passed_is_the_only_verified():
    rep = GateReport()
    for g in Gate:
        rep.record(GateResult(g, GateStatus.PASSED, "ok", {"e": 1}))
    assert rep.label is ResultLabel.VERIFIED


def test_executed_but_untested_is_not_called_static_only():
    from harness.gates.gates import GateReport, GateResult, GateStatus

    report = GateReport()
    for gate in (Gate.G1, Gate.G2, Gate.G3, Gate.G4, Gate.G5, Gate.G6):
        report.record(GateResult(gate, GateStatus.PASSED, "ok"))
    report.record(GateResult(Gate.G7, GateStatus.NOT_AVAILABLE, "no tests"))
    report.finish()
    assert report.label is ResultLabel.PARTIALLY_VALIDATED
