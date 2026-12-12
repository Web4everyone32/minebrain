"""File-backed, namespace-isolated knowledge store.

Layout under MINEBRAIN_HOME (default: ./.minebrain):

    knowledge/<edition>/<version>/state.json          support state + evidence
    knowledge/<edition>/<version>/<kind>.record.json  KnowledgeRecord metadata
    knowledge/<edition>/<version>/<kind>.json         payload

Reads are always scoped to one VersionRef. Cross-version reads exist only via
`open_migration_pair`, which callers must use explicitly for migration tasks.
PostgreSQL + pgvector replaces this in a later phase behind the same API.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .versioning.models import (
    KnowledgeRecord,
    SupportState,
    VersionRef,
    content_hash,
    utcnow,
)


class KnowledgeNotAvailable(LookupError):
    pass


class StateTransitionError(ValueError):
    pass


def default_home() -> Path:
    return Path(os.environ.get("MINEBRAIN_HOME", Path.cwd() / ".minebrain")).resolve()


_KIND_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789_")


def _check_kind(kind: str) -> str:
    if not kind or not set(kind) <= _KIND_CHARS:
        raise ValueError(f"illegal knowledge kind {kind!r}")
    return kind


class VersionKnowledge:
    """Read/write view onto exactly one namespace."""

    def __init__(self, root: Path, ref: VersionRef) -> None:
        self.ref = ref
        self.dir = (root / "knowledge" / ref.edition.value / ref.version).resolve()
        base = (root / "knowledge").resolve()
        if base not in self.dir.parents:
            raise ValueError(f"namespace escapes store root: {ref}")

    # ---- records -------------------------------------------------------
    def put(self, record: KnowledgeRecord, payload: Any) -> KnowledgeRecord:
        if record.ref != self.ref:
            raise ValueError(f"record for {record.ref} cannot be written to {self.ref}")
        kind = _check_kind(record.kind)
        if content_hash(payload) != record.content_hash:
            raise ValueError(f"content hash mismatch for {kind}")
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{kind}.json").write_text(
            json.dumps(payload, sort_keys=True, separators=(",", ":")), encoding="utf-8"
        )
        (self.dir / f"{kind}.record.json").write_text(
            json.dumps(record.to_json(), indent=2), encoding="utf-8"
        )
        return record

    def has(self, kind: str) -> bool:
        return (self.dir / f"{_check_kind(kind)}.record.json").exists()

    def record(self, kind: str) -> KnowledgeRecord:
        path = self.dir / f"{_check_kind(kind)}.record.json"
        if not path.exists():
            raise KnowledgeNotAvailable(f"{kind} is not ingested for {self.ref}")
        rec = KnowledgeRecord.from_json(json.loads(path.read_text(encoding="utf-8")))
        if rec.ref != self.ref:  # defence in depth against hand-edited files
            raise KnowledgeNotAvailable(f"{path} belongs to {rec.ref}, not {self.ref}")
        return rec

    def load(self, kind: str) -> tuple[KnowledgeRecord, Any]:
        rec = self.record(kind)
        payload = json.loads((self.dir / f"{kind}.json").read_text(encoding="utf-8"))
        if content_hash(payload) != rec.content_hash:
            raise KnowledgeNotAvailable(f"{kind} for {self.ref} fails its content hash")
        return rec, payload

    def kinds(self) -> list[str]:
        if not self.dir.exists():
            return []
        return sorted(p.name.removesuffix(".record.json") for p in self.dir.glob("*.record.json"))

    # ---- support state -------------------------------------------------
    def state(self) -> dict[str, Any]:
        path = self.dir / "state.json"
        if not path.exists():
            return {"state": None, "history": []}
        return json.loads(path.read_text(encoding="utf-8"))

    def support_state(self) -> SupportState | None:
        s = self.state()["state"]
        return SupportState(s) if s else None

    def advance(self, new: SupportState, evidence: dict[str, Any]) -> None:
        """Move one step forward (or re-assert the same state). Never skip."""
        current = self.support_state()
        cur_rank = current.rank if current else -1
        if new.rank > cur_rank + 1:
            raise StateTransitionError(
                f"{self.ref}: cannot go from {current} to {new} without intermediate states"
            )
        if new.rank < cur_rank:
            raise StateTransitionError(f"{self.ref}: use demote() to move back from {current}")
        if not evidence:
            raise StateTransitionError("a support-state change requires evidence")
        st = self.state()
        st["state"] = new.value
        st["history"].append({"to": new.value, "at": utcnow(), "evidence": evidence})
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "state.json").write_text(json.dumps(st, indent=2), encoding="utf-8")

    def demote(self, to: SupportState | None, reason: str) -> None:
        st = self.state()
        st["state"] = to.value if to else None
        st["history"].append({"to": st["state"], "at": utcnow(), "evidence": {"demoted": reason}})
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "state.json").write_text(json.dumps(st, indent=2), encoding="utf-8")


@dataclass
class MigrationPair:
    source: VersionKnowledge
    target: VersionKnowledge


class KnowledgeStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or default_home()).resolve()

    def version(self, ref: VersionRef) -> VersionKnowledge:
        return VersionKnowledge(self.root, ref)

    def open_migration_pair(self, source: VersionRef, target: VersionRef) -> MigrationPair:
        """The only sanctioned way to read two namespaces at once."""
        if source.edition != target.edition:
            raise ValueError("cross-edition migration is not supported")
        if source == target:
            raise ValueError("migration needs two different versions")
        return MigrationPair(self.version(source), self.version(target))

    def namespaces(self) -> list[VersionRef]:
        base = self.root / "knowledge"
        out: list[VersionRef] = []
        if base.exists():
            for ed in sorted(p for p in base.iterdir() if p.is_dir()):
                for v in sorted(p for p in ed.iterdir() if p.is_dir()):
                    try:
                        out.append(VersionRef.parse(f"{ed.name}/{v.name}"))
                    except ValueError:
                        continue
        return out

    # Shared (non-versioned) cache, e.g. the manifest itself.
    def cache_path(self, name: str) -> Path:
        p = self.root / "cache"
        p.mkdir(parents=True, exist_ok=True)
        return p / name
