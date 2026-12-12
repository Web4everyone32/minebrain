"""MineBrain command-line interface.

    minebrain versions [--snapshots] [--refresh] [--limit N]
    minebrain ingest java <version|latest-release> [--allow-download] [--refresh-manifest]
    minebrain ingest release-notes [--pages N] [--version V ...]
    minebrain status [<edition>/<version>]
    minebrain validate --edition java --version <id> [--context function|chat]
                       [--file path.mcfunction | COMMAND ...] [--json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.orchestration.validation_pipeline import run_validation
from knowledge.ingestion import changelogs, java_server
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import VersionRef


def _store(args) -> KnowledgeStore:
    return KnowledgeStore(Path(args.home) if args.home else None)


def cmd_versions(args) -> int:
    manifest = java_server.load_manifest(_store(args), refresh=args.refresh)
    print(f"latest release: {manifest.latest['release']}   latest snapshot: {manifest.latest['snapshot']}")
    for e in manifest.releases(include_snapshots=args.snapshots)[: args.limit]:
        print(f"  java/{e.id:<22} {e.type:<9} {e.release_time}")
    return 0


def cmd_ingest_java(args) -> int:
    store = _store(args)
    vk = java_server.discover(store, args.version, refresh_manifest=args.refresh_manifest)
    print(f"discovered {vk.ref}")
    vk = java_server.extract_reports(store, vk.ref, allow_download=args.allow_download)
    print(f"ingested {vk.ref}: {', '.join(vk.kinds())}")
    report = java_server.self_test(vk)
    print(json.dumps(report, indent=2))
    print(f"support state: {vk.support_state().value if vk.support_state() else None}")
    return 0 if report["passed"] else 1


def cmd_ingest_notes(args) -> int:
    store = _store(args)
    manifest = java_server.load_manifest(store, refresh=False)
    res = changelogs.ingest_java_release_notes(
        store, manifest, versions=set(args.version) if args.version else None, max_pages=args.pages)
    print(json.dumps({"stored": res["stored"], "skipped": len(res["skipped"]), "source": res["source"]}, indent=2))
    return 0


def cmd_status(args) -> int:
    store = _store(args)
    refs = [VersionRef.parse(args.namespace)] if args.namespace else store.namespaces()
    if not refs:
        print("no namespaces ingested yet")
    for ref in refs:
        vk = store.version(ref)
        st = vk.support_state()
        print(f"{ref.namespace:<24} {st.value if st else '-':<30} {', '.join(vk.kinds())}")
    return 0


def cmd_validate(args) -> int:
    if args.file:
        text = Path(args.file).read_text(encoding="utf-8")
        lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    else:
        lines = [" ".join(args.command)] if args.command else []
    res = run_validation(_store(args), args.edition, args.version, lines, context=args.context)
    data = res.to_json()
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print(f"target: {data['target']}   result: {data['label'].upper()}")
        for g in data["gates"]:
            print(f"  {g['gate']:<40} {g['status']:<14} {g['summary']}")
        for i, c in enumerate(data["commands"], 1):
            for e in c["syntax_errors"] + c["registry_errors"] + c["schema_errors"]:
                print(f"  line {i}: {e}")
            for u in c["unverified"]:
                print(f"  line {i}: unverified <{u['argument']}> ({u['parser']}): {'; '.join(u['notes'])}")
    return 1 if data["label"] == "rejected" else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="minebrain")
    p.add_argument("--home", help="data directory (default: $MINEBRAIN_HOME or ./.minebrain)")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("versions", help="list Java versions from the official manifest")
    v.add_argument("--snapshots", action="store_true")
    v.add_argument("--refresh", action="store_true", help="re-download the manifest")
    v.add_argument("--limit", type=int, default=20)
    v.set_defaults(fn=cmd_versions)

    ing = sub.add_parser("ingest").add_subparsers(dest="what", required=True)
    j = ing.add_parser("java", help="ingest one Java version's command tree and registries")
    j.add_argument("version")
    j.add_argument("--allow-download", action="store_true",
                   help="permit downloading the official server jar (cached, never redistributed)")
    j.add_argument("--refresh-manifest", action="store_true")
    j.set_defaults(fn=cmd_ingest_java)
    n = ing.add_parser("release-notes", help="ingest official Java release notes")
    n.add_argument("--pages", type=int, default=1)
    n.add_argument("--version", action="append")
    n.set_defaults(fn=cmd_ingest_notes)

    s = sub.add_parser("status")
    s.add_argument("namespace", nargs="?")
    s.set_defaults(fn=cmd_status)

    val = sub.add_parser("validate", help="run gates G1-G8 on commands")
    val.add_argument("--edition", required=True)
    val.add_argument("--version", required=True)
    val.add_argument("--context", choices=["function", "chat"], default="function")
    val.add_argument("--file")
    val.add_argument("--json", action="store_true")
    val.add_argument("command", nargs="*")
    val.set_defaults(fn=cmd_validate)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (java_server.IngestionError, LookupError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
