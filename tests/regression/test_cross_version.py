"""Cross-version regression: the same text must be judged by each version's own data.

Needs java/1.21.4 and java/26.4 ingested (server reports). Skipped otherwise.
Expected differences were read from the two versions' reports on 2026-12-12.
"""

from __future__ import annotations

import pytest

from engine.validators.java_static import JavaKnowledge, validate
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import SupportState, VersionRef

_store = KnowledgeStore()
OLD, NEW = VersionRef.parse("java/1.21.4"), VersionRef.parse("java/26.4")


def _ready(ref):
    st = _store.version(ref).support_state()
    return st is not None and st.rank >= SupportState.STATIC_VALIDATION_AVAILABLE.rank


pytestmark = pytest.mark.skipif(not (_ready(OLD) and _ready(NEW)),
                                reason="needs java/1.21.4 and java/26.4 ingested")


@pytest.fixture(scope="module")
def old():
    return JavaKnowledge.load(_store.version(OLD))


@pytest.fixture(scope="module")
def new():
    return JavaKnowledge.load(_store.version(NEW))


def test_legacy_report_format_parses_fully(old):
    assert any(p.startswith("brigadier:") for p in old.tree.parsers())
    assert not old.tree.arguments_without_parser()


@pytest.mark.parametrize("cmd", [
    "dialog show @a minecraft:server_links",
    "swing @s mainhand",
    "fetchprofile name Notch",
])
def test_commands_new_in_26_4_are_rejected_for_1_21_4(old, new, cmd):
    assert not validate(old, cmd).syntax_ok
    assert validate(new, cmd).syntax_ok, validate(new, cmd).to_json()


@pytest.mark.parametrize("cmd", [
    "summon minecraft:happy_ghast",
    "fillbiome 0 0 0 1 1 1 minecraft:ice_caves",
])
def test_registry_entries_new_in_26_4(old, new, cmd):
    o, n = validate(old, cmd), validate(new, cmd)
    assert o.syntax_ok and not o.registry_ok
    assert n.syntax_ok and n.registry_ok


def test_block_removed_after_1_21_4(old, new):
    cmd = "setblock 0 0 0 minecraft:chain"
    assert validate(old, cmd).registry_ok
    assert not validate(new, cmd).registry_ok


def test_shared_command_valid_in_both(old, new):
    for k in (old, new):
        v = validate(k, "fillbiome ~ ~ ~ ~5 ~5 ~5 minecraft:pale_garden")
        assert v.syntax_ok and v.registry_ok and not v.unverified


def test_pack_formats_come_from_each_jar():
    _, o = _store.version(OLD).load("version_info")
    _, n = _store.version(NEW).load("version_info")
    assert o["pack_version"]["data"] == 61
    assert n["pack_version"]["data_major"] == 129
