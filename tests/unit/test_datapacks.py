from __future__ import annotations

import io
import zipfile

import pytest

from datapacks.generator.build import DatapackSpec, build
from datapacks.model import Datapack, DatapackError, Layout
from datapacks.validation.validate import scan
from engine.validators.java_static import JavaKnowledge
from knowledge.versioning.models import Edition, VersionRef

NEW = Layout("fixture-new", True, {"min_format": [2, 0], "max_format": [2, 0]}, frozenset({"recipe"}))
OLD = Layout("fixture-old", False, {"pack_format": 1}, frozenset({"recipes"}))


@pytest.fixture
def knowledge(store):
    return JavaKnowledge.load(store.version(VersionRef(Edition.JAVA, "fixture-new")))


def spec(**kw):
    base = {"name": "p", "namespace": "demo", "functions": {"go": ["kill @e[type=minecraft:pig]"]}}
    return DatapackSpec.from_dict(base | kw)


def errors(issues):
    return [i.message for i in issues if i.severity == "error"]


def test_layout_names_and_meta_follow_the_version():
    new, old = build(spec(load=["go"]), NEW), build(spec(load=["go"]), OLD)
    assert "data/demo/function/go.mcfunction" in new.files
    assert "data/minecraft/tags/function/load.json" in new.files
    assert "data/demo/functions/go.mcfunction" in old.files
    assert new.meta()["min_format"] == [2, 0] and old.meta()["pack_format"] == 1


def test_scan_finds_syntax_reference_and_folder_errors(knowledge):
    pack = build(spec(functions={"go": ["givee @a stone", "function demo:missing"]}, load=["nothere"]), NEW)
    _, syntax, registry = scan(pack, NEW, knowledge)
    assert any("givee" in m for m in errors(syntax))
    assert any("demo:nothere" in m for m in errors(registry))
    _, syntax, _ = scan(build(spec(), OLD), NEW, knowledge)
    assert any("'function' folder" in m for m in errors(syntax))


def test_spec_rejects_bad_names_and_unknown_fields():
    for kw in ({"namespace": "minecraft"}, {"namespace": "A"}, {"functions": {"../x": ["say a"]}},
               {"functions": {"x": ["say a\nstop"]}}, {"json_files": {"worldgen/x": {}}}):
        with pytest.raises(DatapackError):
            build(spec(**kw), NEW)
    with pytest.raises(DatapackError):
        DatapackSpec.from_dict({"name": "p", "namespace": "d", "evil": 1})


def test_zip_round_trip_is_deterministic():
    pack = build(spec(), NEW)
    assert pack.to_zip() == pack.to_zip()
    assert Datapack.from_zip("p", pack.to_zip()).files == pack.files


@pytest.mark.parametrize("path", ["../evil", "/abs", "data/../../x", "C:/x"])
def test_unsafe_archive_paths_are_refused(path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        info = zipfile.ZipInfo("placeholder")
        info.filename = path
        z.writestr(info, b"x")
    with pytest.raises(DatapackError):
        Datapack.from_zip("p", buf.getvalue())


def test_oversized_archive_is_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data/demo/function/a.mcfunction", b"a" * 2_000_000)
    with pytest.raises(DatapackError):
        Datapack.from_zip("p", buf.getvalue())


def test_backslash_paths_are_refused():
    with pytest.raises(DatapackError):
        Datapack("p").add("data\\demo\\x", "x")
