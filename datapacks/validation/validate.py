"""Static datapack validation, then a load test in a real server.

Static (no server): paths, pack.mcmeta, every function line against the
version's command tree and registries, JSON syntax, folders the version has,
and cross-file references between functions and tags.
Load test (G6): install the pack in a fresh server; it must be enabled, load
without errors naming it, and each function must run.
Behaviour tests (G7): run the entry function, then check the world.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from core.orchestration.validation_pipeline import resolve_knowledge
from core.policies.commands import check_runtime_command
from datapacks.model import NAMESPACE, RESOURCE_PATH, Datapack, DatapackError, Layout, load_layout
from engine.validators.java_static import JavaKnowledge, validate
from harness.behavioural_tests.spec import BehaviourTest, run_test, static_check_probes
from harness.gates.gates import Gate, GateReport, GateResult, GateStatus
from harness.sandbox.server import DatapackRejected
from knowledge.store import KnowledgeNotAvailable, KnowledgeStore

_FUNCTION_REF = re.compile(r"(?:^|\brun\s+|\bschedule\s+)function\s+(#?[a-z0-9_.:/-]+)")


@dataclass
class Issue:
    path: str
    message: str
    line: int | None = None
    severity: str = "error"  # error | unverified

    def to_json(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class Inventory:
    functions: dict[str, list[str]] = field(default_factory=dict)  # id -> executable lines
    tags: dict[str, list[str]] = field(default_factory=dict)  # function tag id -> values


@dataclass
class DatapackResult:
    target: str
    report: GateReport
    issues: list[Issue] = field(default_factory=list)
    load: dict[str, Any] | None = None
    behaviour: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"target": self.target, "label": self.report.label.value, "gates": self.report.to_json()["gates"],
                "issues": [i.to_json() for i in self.issues], "load": self.load, "behaviour": self.behaviour}


def scan(pack: Datapack, layout: Layout, knowledge: JavaKnowledge) -> tuple[Inventory, list[Issue], list[Issue]]:
    """Returns the inventory, structure/syntax issues and registry/reference issues."""
    inv, syntax, registry = Inventory(), [], []
    try:
        meta = pack.meta()
    except DatapackError as e:
        syntax.append(Issue("pack.mcmeta", str(e)))
    else:
        for key, value in layout.pack_meta.items():
            if meta.get(key) != value:
                registry.append(Issue("pack.mcmeta", f"{key} should be {value} for {layout.version}, "
                                                     f"found {meta.get(key)!r}"))
    fn_dir, tag_dir = layout.dir("function"), layout.tag_dir("function")
    wrong_dir = "functions" if layout.singular else "function"

    for path in sorted(pack.files):
        if path in ("pack.mcmeta", "pack.png"):
            continue
        parts = path.split("/")
        if parts[0] != "data" or len(parts) < 4:
            syntax.append(Issue(path, "unexpected file (content lives in data/<namespace>/<folder>/)",
                                severity="unverified"))
            continue
        ns, rest = parts[1], "/".join(parts[2:])
        if not NAMESPACE.fullmatch(ns) or not RESOURCE_PATH.fullmatch(rest):
            syntax.append(Issue(path, "resource locations allow only a-z, 0-9, _ . - /"))
            continue
        if parts[2] == wrong_dir or rest.startswith(f"tags/{wrong_dir}/"):
            syntax.append(Issue(path, f"{layout.version} uses the '{fn_dir}' folder name"))
            continue
        if rest.startswith(fn_dir + "/"):
            if not path.endswith(".mcfunction"):
                syntax.append(Issue(path, "function files end in .mcfunction"))
                continue
            fid = f"{ns}:{rest[len(fn_dir) + 1:-len('.mcfunction')]}"
            lines = []
            for n, raw in enumerate(pack.text(path).splitlines(), 1):
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                refusal = check_runtime_command(line.lstrip("$"))
                if refusal:
                    syntax.append(Issue(path, f"blocked by command policy: {refusal}", n))
                    continue
                if line.startswith("$"):
                    syntax.append(Issue(path, "macro lines cannot be validated statically", n, "unverified"))
                    continue
                if line.endswith("\\"):
                    syntax.append(Issue(path, "line continuation is not supported by this validator", n))
                    continue
                v = validate(knowledge, line)
                syntax += [Issue(path, e, n) for e in v.syntax_errors]
                registry += [Issue(path, e, n) for e in v.registry_errors + v.schema_errors]
                if v.syntax_ok and v.unverified:
                    syntax.append(Issue(path, "has arguments only the server can check", n, "unverified"))
                lines.append(line)
            inv.functions[fid] = lines
            continue
        if not path.endswith(".json"):
            if not path.endswith(".nbt"):
                syntax.append(Issue(path, "unexpected file type", severity="unverified"))
            continue
        try:
            content = json.loads(pack.text(path))
        except ValueError as e:
            syntax.append(Issue(path, f"invalid JSON: {e}"))
            continue
        if rest.startswith(tag_dir + "/"):
            values = content.get("values") if isinstance(content, dict) else None
            if not isinstance(values, list):
                syntax.append(Issue(path, "a tag needs a 'values' list"))
                continue
            tid = f"{ns}:{rest[len(tag_dir) + 1:-len('.json')]}"
            inv.tags[tid] = [v if isinstance(v, str) else str(v.get("id", "")) for v in values
                             if isinstance(v, str) or (isinstance(v, dict) and v.get("required", True))]
            continue
        if parts[2] == "tags":
            registry.append(Issue(path, "tag entries are checked by the server load test", severity="unverified"))
            continue
        folder = "/".join(parts[2:4]) if parts[2] == "worldgen" else parts[2]
        if folder not in layout.folders:
            registry.append(Issue(path, f"{layout.version} has no '{folder}' data folder"))
        else:
            registry.append(Issue(path, "JSON contents are checked by the server load test", severity="unverified"))

    # Cross-file references.
    def check_ref(ref: str, where: str, line: int | None = None) -> None:
        is_tag = ref.startswith("#")
        rid = ref.lstrip("#")
        rid = rid if ":" in rid else f"minecraft:{rid}"
        if rid not in (inv.tags if is_tag else inv.functions):
            kind = "function tag" if is_tag else "function"
            registry.append(Issue(where, f"references {kind} {rid} which is not in this pack", line))

    for fid, lines in inv.functions.items():
        ns, _, p = fid.partition(":")
        for n, line in enumerate(lines, 1):
            for m in _FUNCTION_REF.finditer(line):
                check_ref(m.group(1), f"data/{ns}/{fn_dir}/{p}.mcfunction", n)
    for tid, values in inv.tags.items():
        ns, _, p = tid.partition(":")
        for v in values:
            check_ref(v, f"data/{ns}/{tag_dir}/{p}.json")
    return inv, syntax, registry


def _load_test(rt, pack: Datapack, inv: Inventory) -> tuple[dict[str, Any], list[str]]:
    status = rt.datapack_status(pack.name, pack.namespaces())
    problems: list[str] = []
    if not status["enabled"]:
        problems.append("the server did not enable the datapack")
    own = [ns for ns in pack.namespaces() if ns != "minecraft"]
    errors = [ln for ln in rt.server.log
              if (("ERROR]" in ln or "WARN]" in ln) and any(f"{ns}:" in ln for ns in own))
              or "mandatory fields" in ln or "Error reading pack metadata" in ln]
    problems += list(dict.fromkeys(errors))[:30]
    runs = []
    for fid in sorted(inv.functions):
        r = rt.run(f"function {fid}")
        runs.append(r.to_json())
        if r.status != "succeeded":
            problems.append(f"function {fid}: engine {r.status}: {' | '.join(r.feedback[:2])}")
    return {"enabled": status["enabled"], "errors": problems, "runs": runs}, problems


def validate_datapack(store: KnowledgeStore, edition: str, version: str, pack: Datapack, *,
                      runtime=None, acceptance: list[BehaviourTest] | None = None,
                      entry: str | None = None, allow_test_fixtures: bool = False) -> DatapackResult:
    report = GateReport()
    result = DatapackResult(f"{edition}/{version}", report)

    def done() -> DatapackResult:
        report.finish()
        return result

    resolved = resolve_knowledge(store, edition, version, report, allow_test_fixtures=allow_test_fixtures,
                                 on_target=lambda ns: setattr(result, "target", ns))
    if resolved is None:
        return done()
    ref, knowledge = resolved
    try:
        layout = load_layout(store.version(ref))
    except KnowledgeNotAvailable as e:
        report.record(GateResult(Gate.G3, GateStatus.FAILED, str(e)))
        return done()
    acceptance = list(acceptance or [])
    probe_problems = [p for t in acceptance for p in static_check_probes(t, knowledge)]
    if probe_problems:
        report.record(GateResult(Gate.G3, GateStatus.FAILED, "acceptance tests use unsupported probes",
                                 {"problems": probe_problems}))
        return done()
    try:
        inv, syntax, registry = scan(pack, layout, knowledge)
    except DatapackError as e:
        report.record(GateResult(Gate.G3, GateStatus.FAILED, str(e)))
        return done()
    report.record(GateResult(Gate.G3, GateStatus.PASSED,
                             f"{len(inv.functions)} function(s), {len(inv.tags)} function tag(s), "
                             f"{len(pack.files)} file(s)"))
    result.issues = syntax + registry
    bad = [i for i in syntax if i.severity == "error"]
    if bad:
        report.record(GateResult(Gate.G4, GateStatus.FAILED, f"{len(bad)} syntax/structure error(s)"))
        return done()
    report.record(GateResult(Gate.G4, GateStatus.PASSED, "every function line parses for this version"))
    bad = [i for i in registry if i.severity == "error"]
    if bad:
        report.record(GateResult(Gate.G5, GateStatus.FAILED, f"{len(bad)} registry/reference error(s)"))
        return done()
    unverified = [i for i in result.issues if i.severity == "unverified"]
    report.record(GateResult(Gate.G5, GateStatus.INCONCLUSIVE if unverified else GateStatus.PASSED,
                             f"{len(unverified)} item(s) need the server" if unverified
                             else "registries and references resolve"))
    if runtime is None:
        report.record(GateResult(Gate.G6, GateStatus.NOT_AVAILABLE, "no runtime sandbox configured"))
        return done()

    if any("macro lines" in i.message for i in result.issues):
        report.record(GateResult(Gate.G6, GateStatus.NOT_AVAILABLE,
                                 "packs with macro lines are not run: their commands are only known at run time"))
        return done()
    packs = {pack.name: pack.files}
    try:
        with runtime.open(ref, datapacks=packs) as rt:
            result.load, problems = _load_test(rt, pack, inv)
    except DatapackRejected as e:
        result.load = {"enabled": False, "errors": e.causes, "runs": []}
        problems = [str(e)]
    if problems:
        report.record(GateResult(Gate.G6, GateStatus.FAILED, "; ".join(problems[:3])[:600]))
        return done()
    report.record(GateResult(Gate.G6, GateStatus.PASSED,
                             f"loaded without errors; {len(inv.functions)} function(s) ran in {ref.version}"))

    if not acceptance:
        report.record(GateResult(Gate.G7, GateStatus.NOT_AVAILABLE, "no behavioural tests supplied"))
        return done()
    if not entry or entry not in inv.functions:
        report.record(GateResult(Gate.G7, GateStatus.FAILED,
                                 "behaviour tests need an entry function that is in the pack"))
        return done()
    for test in acceptance:  # one clean server per test
        with runtime.open(ref, datapacks=packs) as rt:
            result.behaviour.append(run_test(rt, test, [f"function {entry}"]).__dict__)
    failed = [t["name"] for t in result.behaviour if t["status"] != "passed"]
    if failed:
        report.record(GateResult(Gate.G7, GateStatus.FAILED, f"behaviour test(s) failed: {', '.join(failed)}"))
        return done()
    report.record(GateResult(Gate.G7, GateStatus.PASSED, f"{len(result.behaviour)} behaviour test(s) passed"))

    # G8: independent re-check of the exported ZIP and the recorded evidence.
    issues = []
    _, syntax2, registry2 = scan(Datapack.from_zip(pack.name, pack.to_zip()), layout, knowledge)
    if any(i.severity == "error" for i in syntax2 + registry2):
        issues.append("static errors appear after a ZIP round trip")
    runs = result.load["runs"]
    if len(runs) != len(inv.functions) or any(r["status"] != "succeeded" for r in runs):
        issues.append("load test runs do not cover every function successfully")
    for t in result.behaviour:
        checks = t["evidence"].get("after", [])
        if not checks or any(c["actual"] is not c["expected"] for c in checks):
            issues.append(f"behaviour evidence for {t['name']} does not support a pass")
    report.record(GateResult(Gate.G8, GateStatus.FAILED if issues else GateStatus.PASSED,
                             "; ".join(issues) or "independent re-check of the exported ZIP and evidence agrees"))
    return done()
