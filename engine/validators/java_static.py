"""Static validation of Java Edition commands against one version's knowledge."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from engine.java.arguments import ArgContext
from engine.java.command_tree import CommandTree, ParseResult
from engine.java.registries import RegistryLookup
from knowledge.store import KnowledgeNotAvailable, VersionKnowledge
from knowledge.versioning.models import Edition, KnowledgeRecord

REQUIRED_KINDS = ("commands_tree",)
OPTIONAL_KINDS = ("registries", "blocks", "datapack_index")


@dataclass
class JavaKnowledge:
    """Everything static validation needs, loaded from ONE namespace."""

    records: dict[str, KnowledgeRecord]
    tree: CommandTree
    registries: RegistryLookup

    @classmethod
    def load(cls, vk: VersionKnowledge) -> "JavaKnowledge":
        if vk.ref.edition is not Edition.JAVA:
            raise KnowledgeNotAvailable(f"{vk.ref} is not a Java Edition namespace")
        records: dict[str, KnowledgeRecord] = {}
        payloads: dict[str, Any] = {}
        for kind in REQUIRED_KINDS + OPTIONAL_KINDS:
            if kind in REQUIRED_KINDS or vk.has(kind):
                rec, payload = vk.load(kind)
                records[kind], payloads[kind] = rec, payload
        return cls(
            records=records,
            tree=CommandTree(payloads["commands_tree"]),
            registries=RegistryLookup(
                payloads.get("registries"), payloads.get("blocks"), payloads.get("datapack_index")
            ),
        )


@dataclass
class StaticValidation:
    command: str
    parse: ParseResult
    syntax_errors: list[str] = field(default_factory=list)
    registry_errors: list[str] = field(default_factory=list)
    schema_errors: list[str] = field(default_factory=list)
    unverified: list[dict[str, Any]] = field(default_factory=list)
    registry_checks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def syntax_ok(self) -> bool:
        return self.parse.ok

    @property
    def registry_ok(self) -> bool:
        return self.parse.ok and not self.registry_errors and not self.schema_errors

    def to_json(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "syntax_ok": self.syntax_ok,
            "registry_ok": self.registry_ok,
            "syntax_errors": self.syntax_errors,
            "registry_errors": self.registry_errors,
            "schema_errors": self.schema_errors,
            "unverified": self.unverified,
            "registry_checks": self.registry_checks,
            "parsed": [
                {"node": s.node, "type": s.type, "text": s.text, "parser": s.parser}
                for s in self.parse.steps
            ],
            "error_cursor": self.parse.cursor,
            "expected": self.parse.expected,
        }


def prepare_line(line: str, context: str) -> tuple[str | None, str | None]:
    """Return (command, error). context: 'function' (mcfunction) or 'chat'."""
    if "\n" in line or "\r" in line:
        return None, "a command must be a single line"
    if context == "chat":
        return (line[1:] if line.startswith("/") else line), None
    if context == "function":
        if line.startswith("/"):
            return None, "mcfunction lines must not start with '/'"
        if line.startswith("$"):
            return None, "macro lines ($) are substituted at runtime and cannot be validated statically"
        return line, None
    return None, f"unknown context {context!r}"


def validate(knowledge: JavaKnowledge, line: str, *, context: str = "function") -> StaticValidation:
    command, err = prepare_line(line, context)
    if command is None:
        return StaticValidation(line, ParseResult(False, line, error=err, cursor=0), syntax_errors=[err or ""])
    result = knowledge.tree.parse(command, ArgContext(knowledge.registries))
    sv = StaticValidation(command, result)
    if not result.ok:
        where = f" at column {result.cursor + 1}" if result.cursor is not None else ""
        hint = f"; expected one of: {', '.join(result.expected)}" if result.expected else ""
        sv.syntax_errors.append(f"{result.error}{where}{hint}")
        return sv
    for step in result.steps:
        o = step.outcome
        if o is None:
            continue
        for chk in o.registry_checks:
            sv.registry_checks.append({"argument": step.node, **chk.__dict__})
            if chk.result == "missing":
                sv.registry_errors.append(
                    f"<{step.node}>: {chk.value} does not exist in {chk.registry} for this version")
        sv.schema_errors.extend(f"<{step.node}>: {e}" for e in o.schema_errors)
        if not o.content_verified:
            sv.unverified.append({"argument": step.node, "parser": step.parser,
                                  "text": step.text, "notes": o.notes})
    return sv
