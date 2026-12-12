from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from knowledge.ingestion.java_server import put_payload, self_test  # noqa: E402
from knowledge.store import KnowledgeStore  # noqa: E402
from knowledge.versioning.models import (  # noqa: E402
    Edition, SourceType, SupportState, VerificationStatus, VersionRef,
)

NEW = VersionRef(Edition.JAVA, "fixture-new")
OLD = VersionRef(Edition.JAVA, "fixture-old")


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def ingest_fixture(store: KnowledgeStore, ref: VersionRef, suffix: str) -> None:
    vk = store.version(ref)
    vk.advance(SupportState.DISCOVERED, {"fixture": True})
    for kind, fname in (("commands_tree", f"commands_fixture_{suffix}.json"),
                        ("registries", f"registries_fixture_{suffix}.json"),
                        ("blocks", f"blocks_fixture_{suffix}.json"),
                        ("datapack_index", f"datapack_index_fixture_{suffix}.json")):
        put_payload(vk, kind, load_fixture(fname), source_url=f"file://tests/fixtures/{fname}",
                    source_type=SourceType.TEST_FIXTURE, verification=VerificationStatus.UNVERIFIED)
    vk.advance(SupportState.INGESTED, {"fixture": True})
    assert self_test(vk)["passed"]


@pytest.fixture
def store(tmp_path) -> KnowledgeStore:
    s = KnowledgeStore(tmp_path)
    ingest_fixture(s, NEW, "new")
    ingest_fixture(s, OLD, "old")
    return s
