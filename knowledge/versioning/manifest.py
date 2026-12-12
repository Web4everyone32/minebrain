"""Java Edition release metadata from Mojang's official version manifest.

Ordering comes from the manifest itself (its list order and `releaseTime`),
never from parsing version strings: ids like "26.4" and "1.21.11" do not sort
meaningfully as semver.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .models import Edition, VersionRef

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


class VersionResolutionError(LookupError):
    pass


@dataclass(frozen=True)
class JavaVersionEntry:
    id: str
    type: str  # "release" | "snapshot" | "old_beta" | "old_alpha"
    release_time: str
    url: str
    sha1: str
    index: int  # position in the manifest: 0 = newest

    @property
    def ref(self) -> VersionRef:
        return VersionRef(Edition.JAVA, self.id)


class JavaManifest:
    def __init__(self, raw: dict[str, Any], *, source_url: str = MANIFEST_URL) -> None:
        if "versions" not in raw or "latest" not in raw:
            raise ValueError("not a Mojang version manifest: missing 'versions'/'latest'")
        self.raw = raw
        self.source_url = source_url
        self.latest: dict[str, str] = dict(raw["latest"])
        self.entries: list[JavaVersionEntry] = [
            JavaVersionEntry(
                id=v["id"], type=v["type"], release_time=v["releaseTime"],
                url=v["url"], sha1=v.get("sha1", ""), index=i,
            )
            for i, v in enumerate(raw["versions"])
        ]
        self._by_id = {e.id: e for e in self.entries}

    @classmethod
    def from_bytes(cls, data: bytes, *, source_url: str = MANIFEST_URL) -> "JavaManifest":
        return cls(json.loads(data), source_url=source_url)

    def get(self, version_id: str) -> JavaVersionEntry:
        try:
            return self._by_id[version_id]
        except KeyError:
            raise VersionResolutionError(
                f"Java Edition version {version_id!r} is not in the official manifest"
            ) from None

    def resolve(self, requested: str) -> JavaVersionEntry:
        """Resolve an exact id, or the explicit aliases 'latest-release'/'latest-snapshot'.

        A bare 'latest' is refused on purpose: the caller must say which channel.
        """
        key = requested.strip()
        if key in {"latest-release", "latest-snapshot"}:
            return self.get(self.latest[key.removeprefix("latest-")])
        if key.lower() in {"latest", "current", "newest", ""}:
            raise VersionResolutionError(
                "ambiguous version: name an exact id, 'latest-release' or 'latest-snapshot'"
            )
        return self.get(key)

    def releases(self, include_snapshots: bool = False) -> list[JavaVersionEntry]:
        return [e for e in self.entries if include_snapshots or e.type == "release"]

    def is_older(self, a: str, b: str) -> bool:
        """True if version a was released before b (by manifest order)."""
        return self.get(a).index > self.get(b).index
