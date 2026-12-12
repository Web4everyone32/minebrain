"""Static validation against synthetic report fixtures (format of real reports)."""

from __future__ import annotations

import pytest

from engine.validators.java_static import JavaKnowledge, validate
from tests.conftest import NEW, OLD


@pytest.fixture
def k_new(store):
    return JavaKnowledge.load(store.version(NEW))


@pytest.fixture
def k_old(store):
    return JavaKnowledge.load(store.version(OLD))


@pytest.mark.parametrize("cmd", [
    "give @a minecraft:diamond 5",
    "give @p diamond",
    "setblock 1 64 -3 minecraft:oak_log[axis=y]",
    "setblock ~ ~1 ~ stone replace",
    "setblock ^ ^ ^1 minecraft:stone",
    "teleport @s 0 100 0",
    "teleport 1.5 ~ -2",
    "teleport @e[type=minecraft:zombie,limit=3,sort=nearest] @s",
    "kill",
    "kill @e[type=!player,distance=..10]",
    "summon minecraft:pig ~ ~ ~",
    "fillbiome ~-2 ~-2 ~-2 ~2 ~2 ~2 minecraft:cherry_grove",
    "fillbiome 0 0 0 5 5 5 minecraft:desert replace #minecraft:is_forest",
    "execute as @a at @s run setblock ~ ~-1 ~ minecraft:grass_block[snowy=true]",
    "execute if block ~ ~ ~ #minecraft:logs run say hello world",
    "scoreboard players set * points 3",
])
def test_valid_commands_parse(k_new, cmd):
    v = validate(k_new, cmd)
    assert v.syntax_ok, v.syntax_errors
    assert v.registry_ok, (v.registry_errors, v.schema_errors)


@pytest.mark.parametrize("cmd, fragment", [
    ("givee @a diamond", "unknown command"),
    ("give @a", "incomplete"),
    ("give @e diamond", "only players"),
    ("teleport @a @e", "only one entity"),
    ("setblock 1.5 64 0 stone", "integer"),
    ("setblock ^ ~ ^ stone", "mix"),
    ("give @a diamond 0", "minimum"),
    ("give  @a diamond", "double space"),
    ("give @a diamond 5 extra", "unexpected"),
    ("kill @x", "unknown selector type"),
    ("kill @e[colour=red]", "unknown selector option"),
    ("execute as @a run", "incomplete"),
    ("testfor @a", "unknown command"),  # Bedrock-only command
])
def test_syntax_errors_detected(k_new, cmd, fragment):
    v = validate(k_new, cmd)
    assert not v.syntax_ok
    assert fragment in " ".join(v.syntax_errors).lower()


@pytest.mark.parametrize("cmd, fragment", [
    ("give @a minecraft:diamond_sword", "minecraft:diamond_sword does not exist"),
    ("summon minecraft:creeper", "minecraft:creeper does not exist"),
    ("fillbiome 0 0 0 1 1 1 minecraft:mushroom_fields", "worldgen/biome"),
    ("setblock 0 0 0 minecraft:oak_log[axis=w]", "invalid value 'w'"),
    ("setblock 0 0 0 minecraft:stone[axis=y]", "has no property"),
    ("kill @e[type=minecraft:dragon]", "entity_type"),
    ("execute if block 0 0 0 #minecraft:nope run kill", "#minecraft:nope"),
])
def test_registry_and_schema_errors(k_new, cmd, fragment):
    v = validate(k_new, cmd)
    assert v.syntax_ok, v.syntax_errors
    assert not v.registry_ok
    assert fragment in " ".join(v.registry_errors + v.schema_errors)


def test_unverified_content_is_flagged_not_passed(k_new):
    v = validate(k_new, "gamemode creative @a")
    assert v.syntax_ok
    assert [u["parser"] for u in v.unverified] == ["minecraft:gamemode"]
    v = validate(k_new, "give @a diamond[custom_name='x']")
    assert v.unverified and "runtime" in v.unverified[0]["notes"][0]
    v = validate(k_new, "kill @n")
    assert v.unverified and "version-dependent" in v.unverified[0]["notes"][0]


def test_version_isolation_same_text_different_result(k_new, k_old):
    """fillbiome and cherry blocks exist in the 'new' fixture only."""
    assert validate(k_new, "fillbiome 0 0 0 1 1 1 minecraft:plains").syntax_ok
    assert not validate(k_old, "fillbiome 0 0 0 1 1 1 minecraft:plains").syntax_ok
    assert validate(k_new, "setblock 0 0 0 minecraft:cherry_log").registry_ok
    old = validate(k_old, "setblock 0 0 0 minecraft:cherry_log")
    assert old.syntax_ok and not old.registry_ok


def test_old_plural_tag_folder_is_read_from_that_versions_data(k_old):
    assert validate(k_old, "execute if block 0 0 0 #minecraft:logs run kill").registry_ok


def test_function_context_rules(k_new):
    assert not validate(k_new, "/kill", context="function").syntax_ok
    assert validate(k_new, "/kill", context="chat").syntax_ok
    assert "macro" in validate(k_new, "$kill $(t)").syntax_errors[0]


# ---- report-format handling (bugs found on the real 26.4 report) ---------
from engine.java.command_tree import normalize_argument  # noqa: E402


def test_current_report_format_is_normalised():
    parser, props = normalize_argument({"type": "argument", "argument": {
        "type": "minecraft:entity", "players_only": True, "single_result": False}})
    assert parser == "minecraft:entity" and props == {"type": "players", "amount": "multiple"}
    parser, props = normalize_argument({"type": "argument", "argument": {
        "type": "minecraft:score_holder", "multiple": False}})
    assert props == {"amount": "single"}
    assert normalize_argument({"type": "argument", "parser": "brigadier:integer",
                               "properties": {"min": 1}}) == ("brigadier:integer", {"min": 1})


def test_self_test_refuses_unreadable_tree_and_demotes(store):
    from knowledge.ingestion.java_server import put_payload, self_test
    from knowledge.versioning.models import SourceType, SupportState, VerificationStatus
    vk = store.version(NEW)
    assert vk.support_state() is SupportState.STATIC_VALIDATION_AVAILABLE
    # An argument node in an unknown shape: no parser can be read from it.
    tree = {"type": "root", "children": {"kill": {"type": "literal", "children": {
        "targets": {"type": "argument", "mystery": {"kind": "minecraft:entity"}, "executable": True}}}}}
    put_payload(vk, "commands_tree", tree, source_url="x", source_type=SourceType.TEST_FIXTURE,
                verification=VerificationStatus.UNVERIFIED)
    report = self_test(vk)
    assert not report["passed"] and report["arguments_without_parser"] == ["kill targets"]
    assert vk.support_state() is SupportState.INGESTED
