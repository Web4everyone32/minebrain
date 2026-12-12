from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.agents.llm_agents import criteria_to_tests, segments_to_ir
from core.brain.brain import Brain, BrainConfig
from core.memory.project_memory import ProjectMemory
from core.providers.base import (
    BudgetExceeded, ProviderError, ProviderRefusal, ScriptedProvider, TokenBudget, get_provider, parse_json_object,
)
from core.providers.claude import FALLBACK_BETA, ClaudeProvider
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import Edition, VersionRef
from tests.unit.test_runtime_harness import FakeProvider, FakeSession, START

REF = VersionRef(Edition.JAVA, "fixture-new")
NO_REQ = {"clarification_needed": None, "summary": "s", "acceptance": []}
STONE_REQ = {"clarification_needed": None, "summary": "place stone", "acceptance": [
    {"kind": "block_placed", "x": 0, "y": 0, "z": 0, "id": "minecraft:stone",
     "selector": None, "objective": None, "range": None}]}


def gen(*cmds):
    return {"commands": [{"segments": [{"kind": "literal", "value": c.split()[0]}] +
                          [{"kind": "raw", "value": w} for w in c.split()[1:]]} for c in cmds],
            "explanation": "", "assumptions": []}


@pytest.fixture
def brain_factory(store, monkeypatch):
    import core.brain.brain as bmod
    # Fixture knowledge is a TEST_FIXTURE source, so G2 would (correctly) reject
    # it; tests opt in to fixtures the same way the pipeline tests do.
    real = bmod.run_validation
    monkeypatch.setattr(bmod, "run_validation", lambda *a, **k: real(*a, allow_test_fixtures=True, **k))

    def make(responses, session=None, **cfg):
        return Brain(store, ScriptedProvider(responses), runtime=FakeProvider(session) if session else None,
                     config=BrainConfig(**cfg), audit=lambda e: None)
    return make


def test_never_assumes_version(brain_factory):
    b = brain_factory([])
    assert b.run("place stone", edition="java", version=None).status == "clarification_needed"
    assert b.run("place stone", edition=None, version="26.4").status == "clarification_needed"
    assert b.run("place stone", edition="java", version="latest").status == "clarification_needed"


def test_bedrock_not_routed_to_java(brain_factory):
    assert brain_factory([]).run("x", edition="bedrock", version="1.21.0").status == "rejected"


def test_debug_loop_corrects_and_verifies(brain_factory):
    b = brain_factory([STONE_REQ, gen("setblok 0 0 0 minecraft:stone"), gen("setblock 0 0 0 minecraft:oak_log"),
                       gen("setblock 0 0 0 minecraft:stone")], FakeSession(START))
    r = b.run("put stone at 0 0 0", edition="java", version="fixture-new")
    assert r.status == "verified", r.attempts
    assert [a["label"] for a in r.attempts] == ["rejected", "rejected", "verified"]


def test_retry_limit_is_enforced(brain_factory):
    b = brain_factory([STONE_REQ] + [gen("setblok 0 0 0 stone")] * 5, FakeSession(START), max_attempts=2)
    r = b.run("x", edition="java", version="fixture-new")
    assert r.status == "rejected" and len(r.attempts) == 2


def test_static_only_without_runtime(brain_factory):
    r = brain_factory([NO_REQ, gen("kill @e[type=minecraft:pig]")]).run("kill pigs", edition="java",
                                                                       version="fixture-new")
    assert r.status == "static_validation_only"


def test_budget_is_hard(brain_factory):
    b = brain_factory([NO_REQ] + [gen("setblok")] * 5, FakeSession(START),
                      budget=TokenBudget(max_calls=2), max_attempts=5)
    r = b.run("x", edition="java", version="fixture-new")
    assert r.status == "rejected" and "budget" in r.message


def test_criteria_are_validated_not_trusted():
    tests, rejected = criteria_to_tests([
        {"kind": "block_placed", "x": 1, "y": 2, "z": 3, "id": "minecraft:stone"},
        {"kind": "block_placed", "x": "1; stop", "y": 2, "z": 3, "id": "minecraft:stone"},
        {"kind": "entity_present", "selector": "@e[type=minecraft:pig]\nstop"},
        {"kind": "score_in_range", "selector": "@s", "objective": "kills", "range": "1.."},
        {"kind": "rm_rf"},
    ])
    assert [t.name for t in tests] == ["block_placed_1_2_3", "score_kills"]
    assert len(rejected) == 3


def test_segments_cannot_inject_lines():
    with pytest.raises(ProviderError):
        segments_to_ir(REF, [{"kind": "literal", "value": "say"}, {"kind": "text", "value": "hi\nstop"}])
    with pytest.raises(ProviderError):
        segments_to_ir(REF, [{"kind": "raw", "value": "say hi"}])
    assert segments_to_ir(REF, [{"kind": "literal", "value": "/kill"}]).render() == "kill"


def test_project_memory_isolation_and_promotion(tmp_path):
    s = KnowledgeStore(tmp_path)
    a, b = ProjectMemory(s, "alpha"), ProjectMemory(s, "beta")
    a.record_result("java/26.4", "r1", ["kill"], "verified", {})
    a.record_result("java/26.4", "r2", ["givee"], "rejected", {})
    assert [e["type"] for e in a.entries()] == ["validated_solution", "attempt"]
    assert b.entries() == []
    assert "VERIFIED" in a.examples_for("java/26.4") and a.examples_for("java/1.21.4") == ""
    assert "```mcfunction" in a.export_markdown()
    for bad in ("../x", "A", ""):
        with pytest.raises(ValueError):
            ProjectMemory(s, bad)


def test_parse_json_object_strict():
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    for bad in ("[1]", "nope", ""):
        with pytest.raises(ProviderError):
            parse_json_object(bad)


def _claude_response(stop="end_turn", text='{"ok": true}'):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)],
                           usage=SimpleNamespace(input_tokens=10, output_tokens=5), model="claude-opus-5-5",
                           stop_details=SimpleNamespace(category="cyber"))


class FakeAnthropic:
    def __init__(self, resp):
        self.calls = []
        create = lambda **kw: (self.calls.append(kw), resp)[1]  # noqa: E731
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))
        self.messages = SimpleNamespace(create=create)


def test_claude_adapter_request_shape():
    fake = FakeAnthropic(_claude_response())
    p = ClaudeProvider(client=fake)
    res = p.complete_json("sys", "user", {"type": "object"})
    call = fake.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["betas"] == [FALLBACK_BETA]
    assert call["fallbacks"] == "default"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "thinking" not in call and "temperature" not in call
    assert res.data == {"ok": True} and res.usage.output_tokens == 5


def test_claude_adapter_refusal_and_truncation():
    with pytest.raises(ProviderRefusal):
        ClaudeProvider(client=FakeAnthropic(_claude_response("refusal"))).complete_json("s", "u", {})
    with pytest.raises(ProviderError):
        ClaudeProvider(client=FakeAnthropic(_claude_response("max_tokens"))).complete_json("s", "u", {})


def test_provider_registry_requires_explicit_models(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError):
        get_provider("ollama")
    with pytest.raises(ProviderError):
        get_provider("openai", model="some-model")
    with pytest.raises(ValueError):
        get_provider("mystery")
    budget = TokenBudget(max_calls=0)
    with pytest.raises(BudgetExceeded):
        budget.before_call()
