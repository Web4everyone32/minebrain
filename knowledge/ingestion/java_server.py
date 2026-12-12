"""Java Edition ingestion: manifest -> version metadata -> server reports.

Pipeline for one version (spec section 8):
  discover()        official manifest + per-version JSON, sha1-checked   -> DISCOVERED
  extract_reports() run that version's server data generator (--reports),
                    read bundled vanilla data for data-driven registries  -> INGESTED
  self_test()       structural checks on the ingested tree/registries     -> STATIC_VALIDATION_AVAILABLE

The server jar is cached under MINEBRAIN_HOME/cache/jars, never committed
or redistributed, and downloading it requires an explicit opt-in flag.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from engine.java.command_tree import CommandTree
from engine.java.arguments import READERS
from engine.java.registries import RegistryLookup

from ..store import KnowledgeStore, VersionKnowledge
from ..versioning.manifest import MANIFEST_URL, JavaManifest
from ..versioning.models import (
    Edition,
    KnowledgeRecord,
    SourceType,
    SupportState,
    VerificationStatus,
    VersionRef,
    content_hash,
    utcnow,
)
from . import http

GENERATOR_TIMEOUT_S = 900
MAX_REPORT_BYTES = 512 * 1024 * 1024


class IngestionError(RuntimeError):
    pass


# ---------------------------------------------------------------- helpers
def put_payload(vk: VersionKnowledge, kind: str, payload: Any, *, source_url: str,
                source_type: SourceType, verification: VerificationStatus,
                compatibility: dict[str, Any] | None = None, notes: str = "") -> KnowledgeRecord:
    rec = KnowledgeRecord(
        edition=vk.ref.edition, version=vk.ref.version, kind=kind,
        source_url=source_url, source_type=source_type, retrieved_at=utcnow(),
        content_hash=content_hash(payload), verification_status=verification,
        compatibility=compatibility or {}, notes=notes,
    )
    return vk.put(rec, payload)


def load_manifest(store: KnowledgeStore, *, refresh: bool, fetcher=http.fetch) -> JavaManifest:
    cache = store.cache_path("java_version_manifest_v2.json")
    if refresh or not cache.exists():
        res = fetcher(MANIFEST_URL)
        JavaManifest.from_bytes(res.body)  # validate before caching
        cache.write_bytes(res.body)
    return JavaManifest.from_bytes(cache.read_bytes())


def java_major_version(java_cmd: str = "java") -> int | None:
    try:
        out = subprocess.run([java_cmd, "-version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out.stderr + out.stdout)
    if not m:
        return None
    major = int(m.group(1))
    return int(m.group(2)) if major == 1 and m.group(2) else major


# ---------------------------------------------------------------- stages
def discover(store: KnowledgeStore, version_id: str, *, refresh_manifest: bool = False,
             fetcher=http.fetch) -> VersionKnowledge:
    manifest = load_manifest(store, refresh=refresh_manifest, fetcher=fetcher)
    entry = manifest.resolve(version_id)
    vk = store.version(entry.ref)
    res = fetcher(entry.url)
    if entry.sha1 and res.sha1 != entry.sha1:
        raise IngestionError(f"version JSON sha1 mismatch for {entry.id}")
    meta = json.loads(res.body)
    if meta.get("id") != entry.id:
        raise IngestionError(f"version JSON id {meta.get('id')!r} does not match {entry.id!r}")
    payload = {
        "id": meta["id"], "type": meta.get("type"), "releaseTime": meta.get("releaseTime"),
        "javaVersion": meta.get("javaVersion"), "server": meta.get("downloads", {}).get("server"),
        "manifest_index": entry.index,
    }
    put_payload(vk, "release_metadata", payload, source_url=entry.url,
                source_type=SourceType.OFFICIAL_MANIFEST,
                verification=VerificationStatus.HASH_VERIFIED)
    if vk.support_state() is None:
        vk.advance(SupportState.DISCOVERED, {"manifest": MANIFEST_URL, "version_json_sha1": res.sha1})
    return vk


def _collect_datapack_index(inner_jar: Path) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """List vanilla data files (ids only) and read version.json from the server jar."""
    files: dict[str, list[str]] = {}
    version_json = None
    with zipfile.ZipFile(inner_jar) as zf:
        for name in zf.namelist():
            p = PurePosixPath(name)
            if name == "version.json":
                version_json = json.loads(zf.read(name))
            if len(p.parts) >= 4 and p.parts[0] == "data" and p.suffix == ".json":
                if any(part in ("..", "") for part in p.parts):
                    continue
                ns = p.parts[1]
                rel = str(PurePosixPath(*p.parts[2:]).with_suffix(""))
                files.setdefault(ns, []).append(rel)
    for v in files.values():
        v.sort()
    return {"files": files}, version_json


def extract_reports(store: KnowledgeStore, ref: VersionRef, *, allow_download: bool,
                    java_cmd: str = "java", workdir: Path | None = None) -> VersionKnowledge:
    if ref.edition is not Edition.JAVA:
        raise IngestionError("server report extraction is Java Edition only")
    vk = store.version(ref)
    _, meta = vk.load("release_metadata")
    server = meta.get("server")
    if not server:
        raise IngestionError(f"{ref} has no official server download")
    need = (meta.get("javaVersion") or {}).get("majorVersion")
    have = java_major_version(java_cmd)
    if need and (have is None or have < need):
        raise IngestionError(f"{ref} needs Java {need}+, found {have}")

    jar = store.cache_path("jars") / f"{server['sha1']}.jar"
    if not jar.exists():
        if not allow_download:
            raise IngestionError(
                f"server jar for {ref} is not cached ({server['size']} bytes from {server['url']}); "
                "re-run with --allow-download to fetch it")
        http.download_verified(server["url"], jar, sha1=server["sha1"], size=server.get("size"))

    tmp = Path(tempfile.mkdtemp(prefix="minebrain-gen-", dir=workdir))
    try:
        shutil.copy2(jar, tmp / "server.jar")
        out_dir = tmp / "generated"
        cmd = [java_cmd, "-DbundlerMainClass=net.minecraft.data.Main", "-jar", "server.jar",
               "--reports", "--output", str(out_dir)]
        proc = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, timeout=GENERATOR_TIMEOUT_S)
        if proc.returncode != 0:
            raise IngestionError(f"data generator failed ({proc.returncode}): {proc.stderr[-2000:]}")
        reports = out_dir / "reports"
        evidence = {"generator_cmd": " ".join(cmd[:-1] + ["<tmp>"]), "server_sha1": server["sha1"]}
        for kind, fname in (("commands_tree", "commands.json"), ("registries", "registries.json"),
                            ("blocks", "blocks.json")):
            f = reports / fname
            if not f.exists():
                if kind == "commands_tree":
                    raise IngestionError(f"generator produced no {fname}")
                continue
            if f.stat().st_size > MAX_REPORT_BYTES:
                raise IngestionError(f"{fname} is unexpectedly large")
            put_payload(vk, kind, json.loads(f.read_text(encoding="utf-8")),
                        source_url=server["url"] + f"#reports/{fname}",
                        source_type=SourceType.SERVER_GENERATED_REPORT,
                        verification=VerificationStatus.HASH_VERIFIED,
                        notes="generated locally by the official server's data generator")
        inner = next(iter((tmp / "versions").glob("*/*.jar")), None) if (tmp / "versions").exists() else None
        if inner is not None:
            index, version_json = _collect_datapack_index(inner)
            put_payload(vk, "datapack_index", index, source_url=server["url"] + "#data/",
                        source_type=SourceType.SERVER_BUNDLED_DATA,
                        verification=VerificationStatus.HASH_VERIFIED)
            if version_json:
                put_payload(vk, "version_info", version_json, source_url=server["url"] + "#version.json",
                            source_type=SourceType.SERVER_BUNDLED_DATA,
                            verification=VerificationStatus.HASH_VERIFIED)
        cur = vk.support_state() or SupportState.DISCOVERED
        if cur.rank < SupportState.INGESTED.rank:
            vk.advance(SupportState.INGESTED, evidence)
        elif cur.rank > SupportState.INGESTED.rank:
            # Fresh payloads must pass the self-test again before use.
            vk.demote(SupportState.INGESTED, "re-ingested; self-test pending")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return vk


def self_test(vk: VersionKnowledge) -> dict[str, Any]:
    """Structural checks before static validation is offered for a namespace."""
    _, tree_raw = vk.load("commands_tree")
    tree = CommandTree(tree_raw)
    regs = vk.load("registries")[1] if vk.has("registries") else None
    blocks = vk.load("blocks")[1] if vk.has("blocks") else None
    data = vk.load("datapack_index")[1] if vk.has("datapack_index") else None
    lookup = RegistryLookup(regs, blocks, data)
    parsers = tree.parsers()
    supported = sorted(p for p in parsers if p in READERS)
    unsupported = sorted(p for p in parsers if p not in READERS)
    bad_redirects = tree.check_redirects()
    no_parser = tree.arguments_without_parser()
    report = {
        "arguments_without_parser": no_parser[:20],
        "commands": len(tree.commands()),
        "parsers_total": len(parsers),
        "parsers_with_static_reader": supported,
        "parsers_without_static_reader": unsupported,
        "bad_redirects": bad_redirects,
        "registries": len(lookup.registry_names()),
        "blocks_report": lookup.has_blocks,
        "datapack_index": lookup.has_data,
    }
    # A tree whose argument nodes we cannot read (e.g. an unrecognised report
    # format) must never be offered for static validation.
    ok = (bool(tree.commands()) and bool(parsers) and not no_parser and not bad_redirects
          and lookup.has_static and lookup.has_blocks)
    report["passed"] = ok
    current = vk.support_state()
    if ok:
        vk.advance(SupportState.STATIC_VALIDATION_AVAILABLE, {"self_test": report})
    elif current and current.rank >= SupportState.STATIC_VALIDATION_AVAILABLE.rank:
        vk.demote(SupportState.INGESTED, "self-test failed: " + json.dumps(
            {k: report[k] for k in ("parsers_total", "bad_redirects", "arguments_without_parser")}))
    return report
