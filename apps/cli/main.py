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
    store = _store(args)
    runtime = acceptance = reviewer = None
    if args.runtime:
        from core.agents.review import deterministic_reviewer
        from harness.execution.runtime import SandboxRuntimeBackend
        runtime = SandboxRuntimeBackend(store, backend=args.sandbox)
        reviewer = deterministic_reviewer()
    if args.expect_biome:
        from harness.behavioural_tests.library import biome_change_test
        x, y, z, biome = args.expect_biome
        acceptance = [biome_change_test(int(x), int(y), int(z), biome)]
    if args.expect_block:
        from harness.behavioural_tests.library import block_placed_test
        x, y, z, block = args.expect_block
        acceptance = (acceptance or []) + [block_placed_test(int(x), int(y), int(z), block)]
    res = run_validation(store, args.edition, args.version, lines, context=args.context,
                         runtime=runtime, acceptance=acceptance, reviewer=reviewer)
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
                if data.get("runtime"):
                    continue
                print(f"  line {i}: unverified <{u['argument']}> ({u['parser']}): {'; '.join(u['notes'])}")
        for run in (data.get("runtime") or {}).get("runs", []):
            print(f"  engine: {run['status']:<11} {run['command']}  {' | '.join(run['feedback'][:2])}")
        for t in data.get("behaviour", []):
            print(f"  behaviour test {t['name']}: {t['status']}")
            for c in t["evidence"].get("after", []):
                mark = "ok " if c["actual"] == c["expected"] else "BAD"
                print(f"    [{mark}] {c['description']}")
    return 1 if data["label"] == "rejected" else 0


def cmd_generate(args) -> int:
    from core.brain.brain import Brain, BrainConfig
    from core.providers.base import TokenBudget, get_provider
    store = _store(args)
    runtime = None
    if args.runtime:
        from harness.execution.runtime import SandboxRuntimeBackend
        runtime = SandboxRuntimeBackend(store, backend=args.sandbox)
    provider = get_provider(args.provider, args.model)
    cfg = BrainConfig(max_attempts=args.max_attempts, budget=TokenBudget(max_calls=args.max_calls))
    report = Brain(store, provider, runtime=runtime, config=cfg).run(
        " ".join(args.request), edition=args.edition, version=args.version, project=args.project)
    if args.json:
        print(json.dumps(report.to_json(), indent=2, default=str))
        return 0 if report.status not in ("rejected", "error") else 1
    print(f"target: {report.target}   result: {report.status.upper()}")
    print(f"  {report.message}")
    for a in report.attempts:
        print(f"  attempt {a['attempt']}: {a.get('label', 'error')}  {a.get('error', '')}")
        for c in a.get("commands", []):
            print(f"      {c}")
    if report.commands:
        print("commands:")
        for c in report.commands:
            print(f"  {c}")
    print(f"budget: {report.budget}   time: {report.seconds}s")
    return 0 if report.status not in ("rejected", "error") else 1


def _print_datapack(data: dict) -> None:
    print(f"target: {data['target']}   result: {data['label'].upper()}")
    for g in data["gates"]:
        print(f"  {g['gate']:<40} {g['status']:<14} {g['summary'][:200]}")
    for i in data["issues"]:
        if i["severity"] == "error":
            print(f"  {i['path']}:{i['line'] or ''} {i['message']}")


def cmd_datapack(args) -> int:
    from datapacks.generator.build import DatapackSpec, build
    from datapacks.migration.migrate import migrate
    from datapacks.model import Datapack, load_layout
    from datapacks.validation.validate import validate_datapack
    from knowledge.versioning.models import Edition, VersionRef
    store = _store(args)
    if args.action == "build":
        ref = VersionRef(Edition.parse(args.edition), args.version)
        spec = DatapackSpec.from_dict(json.loads(Path(args.path).read_text(encoding="utf-8")))
        pack = build(spec, load_layout(store.version(ref)))
        out = Path(args.out or f"{spec.name}-{ref.version}.zip")
        out.write_bytes(pack.to_zip())
        print(f"wrote {out} (not validated; run `minebrain datapack validate`)")
        return 0
    pack = Datapack.load(Path(args.path))
    if args.action == "migrate":
        report = migrate(store, pack, VersionRef(Edition.parse(args.edition), args.from_version),
                         VersionRef(Edition.parse(args.edition), args.version))
        out = Path(args.out or f"{pack.name}-{args.version}.zip")
        out.write_bytes(report.pack.to_zip())
        data = report.to_json()
        print(json.dumps(data, indent=2) if args.json else
              "\n".join([f"migrated {data['source']} -> {data['target']}, wrote {out}"] + data["changes"] +
                        [f"NEEDS MANUAL WORK {i['path']}:{i['line'] or ''} {i['message']}"
                         for i in data["issues"] if i["severity"] == "error"]))
        return 1 if report.needs_manual_work else 0
    runtime = None
    if args.runtime:
        from harness.execution.runtime import SandboxRuntimeBackend
        runtime = SandboxRuntimeBackend(store, backend=args.sandbox)
    acceptance = []
    if args.expect_block:
        from harness.behavioural_tests.library import block_placed_test
        x, y, z, block = args.expect_block
        acceptance.append(block_placed_test(int(x), int(y), int(z), block))
    res = validate_datapack(store, args.edition, args.version, pack, runtime=runtime,
                            acceptance=acceptance, entry=args.entry)
    data = res.to_json()
    print(json.dumps(data, indent=2, default=str)) if args.json else _print_datapack(data)
    return 1 if data["label"] == "rejected" else 0


def cmd_memory(args) -> int:
    from core.memory.project_memory import ProjectMemory
    print(ProjectMemory(_store(args), args.project).export_markdown())
    return 0


def cmd_eula(args) -> int:
    from harness.sandbox.server import EULA_URL, accept_eula, eula_accepted
    store = _store(args)
    if args.action == "accept":
        print(f"recorded acceptance of {EULA_URL} in {accept_eula(store, 'minebrain eula accept (CLI)')}")
    else:
        print("accepted" if eula_accepted(store) else f"not accepted; read {EULA_URL}")
    return 0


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
    val.add_argument("--runtime", action="store_true",
                     help="also execute in a disposable sandbox server (G6) and review (G8)")
    val.add_argument("--sandbox", choices=["auto", "docker", "local"], default="auto")
    val.add_argument("--expect-biome", nargs=4, metavar=("X", "Y", "Z", "BIOME"),
                     help="behavioural test: biome at X Y Z becomes BIOME, surroundings unchanged")
    val.add_argument("--expect-block", nargs=4, metavar=("X", "Y", "Z", "BLOCK"),
                     help="behavioural test: BLOCK is placed at X Y Z")
    val.add_argument("command", nargs="*")
    val.set_defaults(fn=cmd_validate)

    g = sub.add_parser("generate", help="AI: request -> acceptance tests -> commands -> gates, with retries")
    g.add_argument("--edition", help="java or bedrock (required; never assumed)")
    g.add_argument("--version", help="exact version id (required; never assumed)")
    g.add_argument("--provider", default="claude", help="claude, openai, gemini, ollama or lmstudio")
    g.add_argument("--model", help="model id (default for claude: claude-opus-5-5)")
    g.add_argument("--project", help="project memory to read from and write to")
    g.add_argument("--runtime", action="store_true", help="execute and behaviour-test in a sandbox server")
    g.add_argument("--sandbox", choices=["auto", "docker", "local"], default="auto")
    g.add_argument("--max-attempts", type=int, default=3)
    g.add_argument("--max-calls", type=int, default=12, help="hard limit on LLM calls")
    g.add_argument("--json", action="store_true")
    g.add_argument("request", nargs="+")
    g.set_defaults(fn=cmd_generate)

    dp = sub.add_parser("datapack", help="build, validate or migrate datapacks").add_subparsers(
        dest="action", required=True)
    for action, help_text in (("build", "build a ZIP from a JSON spec"),
                              ("validate", "validate (and with --runtime, load-test) a folder or ZIP"),
                              ("migrate", "carry a folder or ZIP to another version")):
        d = dp.add_parser(action, help=help_text)
        d.add_argument("path")
        d.add_argument("--edition", required=True)
        d.add_argument("--version", required=True, help="exact target version")
        d.add_argument("--json", action="store_true")
        d.set_defaults(fn=cmd_datapack)
        if action in ("build", "migrate"):
            d.add_argument("--out")
        if action == "migrate":
            d.add_argument("--from-version", required=True)
        if action == "validate":
            d.add_argument("--runtime", action="store_true")
            d.add_argument("--sandbox", choices=["auto", "docker", "local"], default="auto")
            d.add_argument("--entry", help="function to run for behaviour tests, e.g. demo:start")
            d.add_argument("--expect-block", nargs=4, metavar=("X", "Y", "Z", "BLOCK"))

    m = sub.add_parser("memory", help="export a project's memory as Markdown")
    m.add_argument("project")
    m.set_defaults(fn=cmd_memory)

    eu = sub.add_parser("eula", help="record that you accept the Minecraft EULA (https://aka.ms/MinecraftEULA)")
    eu.add_argument("action", choices=["accept", "status"])
    eu.set_defaults(fn=cmd_eula)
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
