"""Core version and knowledge-record models.

Every piece of knowledge in MineBrain is bound to exactly one (edition, version)
namespace. Nothing here knows which version is "latest": that is always resolved
from authoritative metadata at runtime.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


_VERSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\- ]{0,63}")


class Edition(str, Enum):
    JAVA = "java"
    BEDROCK = "bedrock"

    @classmethod
    def parse(cls, value: str) -> "Edition":
        try:
            return cls(value.strip().lower())
        except ValueError as exc:
            raise ValueError(
                f"Unknown edition {value!r}; expected one of {[e.value for e in cls]}"
            ) from exc


class SupportState(str, Enum):
    """Ordered support states for a knowledge namespace (spec section 8)."""

    DISCOVERED = "discovered"
    INGESTED = "ingested"
    STATIC_VALIDATION_AVAILABLE = "static_validation_available"
    RUNTIME_VALIDATION_AVAILABLE = "runtime_validation_available"
    FULLY_REGRESSION_TESTED = "fully_regression_tested"

    @property
    def rank(self) -> int:
        return list(SupportState).index(self)


class SourceType(str, Enum):
    OFFICIAL_MANIFEST = "official_manifest"
    OFFICIAL_RELEASE_NOTES = "official_release_notes"
    SERVER_GENERATED_REPORT = "server_generated_report"
    SERVER_BUNDLED_DATA = "server_bundled_data"
    OFFICIAL_DOCUMENTATION = "official_documentation"
    COMMUNITY = "community"
    TEST_FIXTURE = "test_fixture"


AUTHORITATIVE_SOURCES = frozenset(
    {
        SourceType.OFFICIAL_MANIFEST,
        SourceType.OFFICIAL_RELEASE_NOTES,
        SourceType.SERVER_GENERATED_REPORT,
        SourceType.SERVER_BUNDLED_DATA,
        SourceType.OFFICIAL_DOCUMENTATION,
    }
)


class VerificationStatus(str, Enum):
    UNVERIFIED = "unverified"
    HASH_VERIFIED = "hash_verified"  # bytes match an official checksum
    SELF_TESTED = "self_tested"  # passed MineBrain's own consistency checks
    RUNTIME_VERIFIED = "runtime_verified"


@dataclass(frozen=True, order=True)
class VersionRef:
    """An exact (edition, version id) pair. Never a range, never 'latest'."""

    edition: Edition
    version: str

    def __post_init__(self) -> None:
        v = self.version.strip()
        if not v:
            raise ValueError("version id must not be empty")
        if v.lower() in {"latest", "current", "newest"}:
            raise ValueError(
                "version aliases must be resolved against the manifest before "
                "building a VersionRef"
            )
        # Version ids become directory names: allow only what Mojang ids use
        # (e.g. "26.4", "1.21.4", "26.4-rc-1", "3D Shareware v1.34") and block
        # path traversal.
        if not _VERSION_ID.fullmatch(v) or ".." in v:
            raise ValueError(f"illegal characters in version id {v!r}")
        object.__setattr__(self, "version", v)

    @property
    def namespace(self) -> str:
        return f"{self.edition.value}/{self.version}"

    @classmethod
    def parse(cls, namespace: str) -> "VersionRef":
        edition, sep, version = namespace.partition("/")
        if not sep:
            raise ValueError(f"namespace must look like 'java/<version>', got {namespace!r}")
        return cls(Edition.parse(edition), version)

    def __str__(self) -> str:
        return self.namespace


def content_hash(data: bytes | str | Any) -> str:
    """sha256 of raw bytes, or of canonical JSON for structured data."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    elif not isinstance(data, (bytes, bytearray)):
        data = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class KnowledgeRecord:
    """Metadata every knowledge artefact must carry (spec section 7)."""

    edition: Edition
    version: str
    kind: str  # e.g. "commands_tree", "registries", "blocks", "release_notes"
    source_url: str
    source_type: SourceType
    retrieved_at: str
    content_hash: str
    verification_status: VerificationStatus
    compatibility: dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    @property
    def ref(self) -> VersionRef:
        return VersionRef(self.edition, self.version)

    @property
    def authoritative(self) -> bool:
        return self.source_type in AUTHORITATIVE_SOURCES

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["edition"] = self.edition.value
        d["source_type"] = self.source_type.value
        d["verification_status"] = self.verification_status.value
        d["authoritative"] = self.authoritative
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "KnowledgeRecord":
        return cls(
            edition=Edition(d["edition"]),
            version=d["version"],
            kind=d["kind"],
            source_url=d["source_url"],
            source_type=SourceType(d["source_type"]),
            retrieved_at=d["retrieved_at"],
            content_hash=d["content_hash"],
            verification_status=VerificationStatus(d["verification_status"]),
            compatibility=d.get("compatibility", {}),
            notes=d.get("notes", ""),
        )
