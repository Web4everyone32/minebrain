"""Version migration: carry a datapack from one exact version to another.

Deterministic only. It renames folders to the target's naming, rewrites
pack.mcmeta, and re-validates everything against the target version. Lines
that no longer parse are reported for manual rewriting; they are never
silently changed or dropped.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from datapacks.model import Datapack, DatapackError, load_layout
from datapacks.validation.validate import Issue, scan
from engine.validators.java_static import JavaKnowledge
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import VersionRef

_KINDS = ("function", "recipe", "loot_table", "advancement", "predicate", "item_modifier", "structure")
_TAG_KINDS = ("function", "block", "item", "entity_type", "fluid", "game_event")


@dataclass
class MigrationReport:
    source: str
    target: str
    pack: Datapack
    changes: list[str] = field(default_factory=list)
    source_issues: list[Issue] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def needs_manual_work(self) -> bool:
        return any(i.severity == "error" for i in self.issues)

    def to_json(self) -> dict[str, Any]:
        return {"source": self.source, "target": self.target, "needs_manual_work": self.needs_manual_work,
                "changes": self.changes, "source_issues": [i.to_json() for i in self.source_issues],
                "issues": [i.to_json() for i in self.issues], "files": sorted(self.pack.files)}


def migrate(store: KnowledgeStore, pack: Datapack, source: VersionRef, target: VersionRef) -> MigrationReport:
    pair = store.open_migration_pair(source, target)
    src_layout, dst_layout = load_layout(pair.source), load_layout(pair.target)
    src_knowledge, dst_knowledge = JavaKnowledge.load(pair.source), JavaKnowledge.load(pair.target)
    _, s_syn, s_reg = scan(pack, src_layout, src_knowledge)

    out = Datapack(pack.name)
    changes: list[str] = []
    try:
        description = pack.meta().get("description", pack.name)
    except DatapackError:
        description = pack.name
    renames: dict[str, str] = {}
    tag_renames: dict[str, str] = {}
    if src_layout.singular != dst_layout.singular:
        renames = {src_layout.dir(k): dst_layout.dir(k) for k in _KINDS}
        tag_renames = {src_layout.dir(k): dst_layout.dir(k) for k in _TAG_KINDS}
    for path, data in pack.files.items():
        if path == "pack.mcmeta":
            continue
        parts = path.split("/")
        if len(parts) > 3 and parts[0] == "data":
            if parts[2] == "tags" and parts[3] in tag_renames:
                parts[3] = tag_renames[parts[3]]
            elif parts[2] in renames:
                parts[2] = renames[parts[2]]
        new = "/".join(parts)
        if new != path:
            changes.append(f"renamed {path} -> {new}")
        out.add(new, data)
    out.add("pack.mcmeta",
            json.dumps({"pack": {"description": description, **dst_layout.pack_meta}}, indent=2) + "\n")
    changes.append(f"pack.mcmeta set to {dst_layout.pack_meta}")

    _, d_syn, d_reg = scan(out, dst_layout, dst_knowledge)
    return MigrationReport(source.namespace, target.namespace, out, changes,
                           [i for i in s_syn + s_reg if i.severity == "error"], d_syn + d_reg)
