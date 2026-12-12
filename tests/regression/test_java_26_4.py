"""Regression tests against REAL Java 26.4 knowledge (server-generated reports).

These run only when java/26.4 has been ingested into MINEBRAIN_HOME
(default ./.minebrain):

    minebrain ingest java 26.4 --allow-download

Generated game data is never committed, so CI skips these tests. Expected
outcomes were checked by hand against the 26.4 reports on 2026-12-12.
"""

from __future__ import annotations

import pytest

from core.orchestration.validation_pipeline import run_validation
from engine.validators.java_static import JavaKnowledge, validate
from harness.gates.gates import Gate, GateStatus, ResultLabel
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import SupportState, VersionRef

REF = VersionRef.parse("java/26.4")
_store = KnowledgeStore()
_vk = _store.version(REF)
pytestmark = pytest.mark.skipif(
    (_vk.support_state() or SupportState.DISCOVERED).rank < SupportState.STATIC_VALIDATION_AVAILABLE.rank,
    reason="java/26.4 not ingested; run: minebrain ingest java 26.4 --allow-download",
)


@pytest.fixture(scope="module")
def k():
    return JavaKnowledge.load(_vk)


def test_knowledge_is_authoritative_and_bound_to_26_4(k):
    for rec in k.records.values():
        assert rec.authoritative, rec
        assert rec.ref == REF


VALID = [
    "give @a minecraft:diamond 64",
    "tp @s 0 100 0",
    "teleport @e[type=minecraft:zombie,distance=..10,limit=1,sort=nearest] ~ ~10 ~",
    "setblock 0 64 0 minecraft:oak_stairs[facing=north,half=top]",
    "fill ~-3 ~ ~-3 ~3 ~ ~3 minecraft:stone replace minecraft:dirt",
    "fillbiome ~ ~ ~ ~ ~ ~ minecraft:cherry_grove",
    "fillbiome 0 0 0 10 10 10 minecraft:desert replace #minecraft:is_forest",
    "execute as @a at @s if block ~ ~-1 ~ #minecraft:logs run say on a log",
    "summon minecraft:zombie ~ ~ ~",
    "effect give @a minecraft:speed 30 1 true",
    "time add 1d",
    "weather clear 6000",
    "kill @e[type=!minecraft:player]",
    "particle minecraft:flame ~ ~1 ~ 0.1 0.1 0.1 0.01 10",
    "loot give @p loot minecraft:chests/simple_dungeon",
    "locate biome minecraft:plains",
    "attribute @s minecraft:max_health base set 40",
    "place feature minecraft:fancy_oak",
]


@pytest.mark.parametrize("cmd", VALID)
def test_valid_in_26_4(k, cmd):
    v = validate(k, cmd)
    assert v.syntax_ok and v.registry_ok and not v.unverified, v.to_json()


@pytest.mark.parametrize("cmd, why", [
    ("testfor @a", "Bedrock-only command"),
    ("replaceitem entity @s slot.weapon.mainhand minecraft:stone", "removed from Java (replaced by /item)"),
    ("effect @a speed 30 1", "pre-1.13 /effect syntax"),
    ("give @a minecraft:diamond 0", "count below the report's min of 1"),
    ("tp @a @e", "destination must be a single entity"),
])
def test_syntax_rejected_in_26_4(k, cmd, why):
    assert not validate(k, cmd).syntax_ok, why


@pytest.mark.parametrize("cmd", [
    "summon minecraft:fake_mob",
    "setblock 0 0 0 minecraft:oak_log[axis=w]",
    "fillbiome 0 0 0 1 1 1 minecraft:not_a_biome",
    "place feature minecraft:no_such_feature",
])
def test_registry_rejected_in_26_4(k, cmd):
    v = validate(k, cmd)
    assert v.syntax_ok and not v.registry_ok


@pytest.mark.parametrize("cmd, parser", [
    ("gamemode creative @a", "minecraft:gamemode"),
    ("tellraw @a {text:\"hi\"}", "minecraft:component"),
    ("kill @n", "minecraft:entity"),
    ("data merge entity @s {Glowing:1b}", "minecraft:nbt_compound_tag"),
])
def test_needs_runtime_in_26_4(k, cmd, parser):
    v = validate(k, cmd)
    assert v.syntax_ok and v.registry_ok
    assert parser in [u["parser"] for u in v.unverified]


def test_pipeline_label_is_static_validation_only():
    res = run_validation(_store, "java", "26.4", ["fillbiome ~ ~ ~ ~ ~ ~ minecraft:cherry_grove"])
    assert res.report.label is ResultLabel.STATIC_VALIDATION_ONLY
    assert res.report.status(Gate.G2) is GateStatus.PASSED
    assert res.report.status(Gate.G6) is GateStatus.NOT_AVAILABLE
