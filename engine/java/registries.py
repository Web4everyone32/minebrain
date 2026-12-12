"""Registry lookups for one Java Edition version.

Sources (all extracted from that version's own server distribution):
- registries.json  built-in registries (data generator `--reports`)
- blocks.json      block ids with their state properties (`--reports`)
- datapack index   ids of data-driven registries (biomes, enchantments, ...)
                   and tags, listed from the vanilla data bundled in the jar
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def normalize_id(raw: str) -> str:
    return raw if ":" in raw else f"minecraft:{raw}"


class RegistryLookup:
    """Answer: does id X exist in registry R?  -> True / False / None (unknown)."""

    def __init__(
        self,
        registries: dict[str, Any] | None,
        blocks: dict[str, Any] | None,
        datapack_index: dict[str, Any] | None = None,
    ) -> None:
        self._static: dict[str, set[str]] = {
            name: set(body.get("entries", {})) for name, body in (registries or {}).items()
        }
        self._blocks: dict[str, dict[str, list[str]]] = {
            bid: dict(body.get("properties", {})) for bid, body in (blocks or {}).items()
        }
        files: dict[str, list[str]] = (datapack_index or {}).get("files", {})
        self._data_files: dict[str, set[str]] = {ns: set(paths) for ns, paths in files.items()}

    @property
    def has_static(self) -> bool:
        return bool(self._static)

    @property
    def has_blocks(self) -> bool:
        return bool(self._blocks)

    @property
    def has_data(self) -> bool:
        return bool(self._data_files)

    def registry_names(self) -> list[str]:
        return sorted(self._static)

    def _data_ids(self, folder: str) -> set[str] | None:
        if not self._data_files:
            return None
        prefix = folder.rstrip("/") + "/"
        out = set()
        for ns, paths in self._data_files.items():
            for p in paths:
                if p.startswith(prefix):
                    out.add(f"{ns}:{p[len(prefix):]}")
        return out

    def contains(self, registry: str, rid: str) -> bool | None:
        registry = normalize_id(registry)
        rid = normalize_id(rid)
        if registry in self._static:
            return rid in self._static[registry]
        ids = self._data_ids(registry.split(":", 1)[1])
        if ids:  # an empty folder means "this is not a data-driven registry we know"
            return rid in ids
        return None

    def ids(self, registry: str) -> set[str] | None:
        registry = normalize_id(registry)
        if registry in self._static:
            return set(self._static[registry])
        ids = self._data_ids(registry.split(":", 1)[1])
        return ids or None

    def contains_data(self, folders: list[str], rid: str) -> tuple[bool | None, str | None]:
        """Check the first candidate data folder that exists in this version's data.

        Used where a folder was renamed between versions (e.g. configured
        features: `worldgen/configured_feature` -> `worldgen/feature` in 26.x).
        Returns (found, folder_used); (None, None) if no candidate exists.
        """
        rid = normalize_id(rid)
        for folder in folders:
            ids = self._data_ids(folder)
            if ids:
                return rid in ids, folder
        return None, None

    def contains_tag(self, registry: str, tag: str) -> bool | None:
        if not self._data_files:
            return None
        path = normalize_id(registry).split(":", 1)[1]
        tag = normalize_id(tag)
        # Tag folders were plural before Java 1.21 ("tags/blocks"); the data
        # bundled with the target version decides which form exists.
        for folder in (f"tags/{path}", f"tags/{path}s"):
            ids = self._data_ids(folder)
            if ids and tag in ids:
                return True
        return False

    def block_properties(self, block_id: str) -> dict[str, list[str]] | None:
        return self._blocks.get(normalize_id(block_id))

    def has_block(self, block_id: str) -> bool | None:
        if not self._blocks:
            return None
        return normalize_id(block_id) in self._blocks


@dataclass
class SelectorCapabilities:
    """Which selector variables the target version accepts.

    Derived at ingestion from manifest ordering + a sourced capability table
    (knowledge/versioning/capabilities.py); `None` means unknown.
    """

    variables: frozenset[str] | None = None
    unverified_variables: frozenset[str] = field(default_factory=frozenset)
