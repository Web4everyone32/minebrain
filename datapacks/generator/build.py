"""Build a datapack for one exact version from a structured spec."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from datapacks.model import NAMESPACE, RESOURCE_PATH, Datapack, DatapackError, Layout

JSON_KINDS = ("recipe", "loot_table", "advancement", "predicate", "item_modifier")


@dataclass
class DatapackSpec:
    name: str
    namespace: str
    description: str = ""
    functions: dict[str, list[str]] = field(default_factory=dict)  # path -> lines
    load: list[str] = field(default_factory=list)  # function ids run on load
    tick: list[str] = field(default_factory=list)  # function ids run every tick
    function_tags: dict[str, list[str]] = field(default_factory=dict)  # tag id -> function ids
    json_files: dict[str, dict[str, Any]] = field(default_factory=dict)  # "recipe/name" -> content

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DatapackSpec":
        if not isinstance(data, dict):
            raise DatapackError("a datapack spec is a JSON object")
        unknown = set(data) - set(cls.__dataclass_fields__)
        if unknown:
            raise DatapackError(f"unknown spec fields: {', '.join(sorted(unknown))}")
        try:
            return cls(**data)
        except TypeError as e:
            raise DatapackError(str(e)) from None


def _check(pattern: re.Pattern[str], value: str, what: str) -> str:
    if not pattern.fullmatch(value) or any(p in ("", ".", "..") for p in value.split("/")):
        raise DatapackError(f"invalid {what} {value!r} (lowercase a-z, 0-9, _ . - /)")
    return value


def qualify(ref: str, namespace: str) -> str:
    return ref if ":" in ref else f"{namespace}:{ref}"


def build(spec: DatapackSpec, layout: Layout) -> Datapack:
    ns = _check(NAMESPACE, spec.namespace, "namespace")
    if ns == "minecraft":
        raise DatapackError("put new content in your own namespace, not 'minecraft'")
    pack = Datapack(spec.name)
    pack.add("pack.mcmeta", json.dumps(
        {"pack": {"description": spec.description or spec.name, **layout.pack_meta}}, indent=2) + "\n")
    for path, lines in spec.functions.items():
        _check(RESOURCE_PATH, path, "function path")
        if any("\n" in ln or "\r" in ln for ln in lines):
            raise DatapackError(f"function {path}: one command per line entry")
        pack.add(f"data/{ns}/{layout.dir('function')}/{path}.mcfunction", "\n".join(lines) + "\n")
    tags = dict(spec.function_tags)
    for tag, values in (("minecraft:load", spec.load), ("minecraft:tick", spec.tick)):
        if values:
            tags[tag] = [qualify(v, ns) for v in values]
    for tag, values in tags.items():
        tag_ns, _, tag_path = qualify(tag, ns).partition(":")
        _check(NAMESPACE, tag_ns, "tag namespace")
        _check(RESOURCE_PATH, tag_path, "tag path")
        pack.add(f"data/{tag_ns}/{layout.tag_dir('function')}/{tag_path}.json",
                 json.dumps({"values": [qualify(v, ns) for v in values]}, indent=2) + "\n")
    for key, content in spec.json_files.items():
        kind, _, path = key.partition("/")
        if kind not in JSON_KINDS or not path:
            raise DatapackError(f"json_files keys look like '<kind>/<path>', kind one of {', '.join(JSON_KINDS)}")
        _check(RESOURCE_PATH, path, f"{kind} path")
        pack.add(f"data/{ns}/{layout.dir(kind)}/{path}.json", json.dumps(content, indent=2) + "\n")
    return pack
