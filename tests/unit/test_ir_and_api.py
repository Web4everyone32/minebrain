from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from engine.compiler.ir import (
    BlockState, Coord, Coordinates, Literal, ResourceId, Selector, Text, java,
)
from engine.validators.java_static import JavaKnowledge, validate
from tests.conftest import NEW


def test_renderer_is_deterministic_and_validated(store):
    ir = java(
        "fixture-new",
        Literal("execute"), Literal("as"), Selector("a"), Literal("at"), Selector("s"), Literal("run"),
        Literal("setblock"), Coordinates((Coord("rel"), Coord("rel", -1), Coord("rel"))),
        BlockState(ResourceId("oak_log"), (("axis", "y"),)),
    )
    text = ir.render()
    assert text == "execute as @a at @s run setblock ~ ~-1 ~ minecraft:oak_log[axis=y]"
    assert ir.render() == text
    v = validate(JavaKnowledge.load(store.version(NEW)), text)
    assert v.syntax_ok and v.registry_ok


def test_renderer_refuses_malformed_ir():
    with pytest.raises(ValueError):
        Coordinates((Coord("local"), Coord("rel"), Coord("local"))).render()
    with pytest.raises(ValueError):
        Text("two words").render()
    with pytest.raises(ValueError):
        java("fixture-new", Selector("a")).render()
    assert Text("two words", mode="phrase").render() == '"two words"'


def test_api_validate_and_versions(store, monkeypatch):
    import apps.api.main as api
    monkeypatch.setattr(api, "get_store", lambda: store)
    client = TestClient(api.app)
    versions = client.get("/versions").json()
    assert {v["namespace"] for v in versions} == {"java/fixture-new", "java/fixture-old"}
    # Fixtures are not authoritative, so the public API rejects them at G2.
    r = client.post("/commands/validate", json={"edition": "java", "version": "fixture-new",
                                                 "commands": ["kill"]})
    assert r.status_code == 200
    assert r.json()["label"] == "rejected"
    assert client.post("/commands/validate", json={"edition": "java", "version": "fixture-new",
                                                   "commands": []}).status_code == 422
    assert client.get("/versions/java/..%2Fx").status_code in (404, 422)
