"""Version-bound intermediate representation for Minecraft commands.

Generators (LLM-backed or not) emit this structure rather than free text.
`render()` turns it into command text deterministically; the text then goes
through the target version's validator. The IR never claims validity itself.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Union

from knowledge.versioning.models import Edition, VersionRef

_PLAIN_WORD = re.compile(r"^[0-9A-Za-z_\-.+]+$")


@dataclass(frozen=True)
class Literal:
    value: str


@dataclass(frozen=True)
class Coord:
    kind: str  # "abs" | "rel" (~) | "local" (^)
    value: float | int | None = None

    def render(self) -> str:
        v = "" if self.value is None else _num(self.value)
        if self.kind == "abs":
            if self.value is None:
                raise ValueError("absolute coordinate needs a value")
            return v
        prefix = {"rel": "~", "local": "^"}[self.kind]
        return prefix + ("" if self.value in (None, 0) else v)


@dataclass(frozen=True)
class Coordinates:
    coords: tuple[Coord, ...]

    def render(self) -> str:
        kinds = {c.kind for c in self.coords}
        if "local" in kinds and kinds != {"local"}:
            raise ValueError("cannot mix local (^) and world coordinates")
        return " ".join(c.render() for c in self.coords)


@dataclass(frozen=True)
class ResourceId:
    path: str
    namespace: str = "minecraft"
    tag: bool = False

    def render(self) -> str:
        return ("#" if self.tag else "") + f"{self.namespace}:{self.path}"


@dataclass(frozen=True)
class Selector:
    variable: str  # "p" "a" "r" "s" "e" "n"
    options: tuple[tuple[str, str], ...] = ()

    def render(self) -> str:
        if len(self.variable) != 1:
            raise ValueError("selector variable is one character")
        if not self.options:
            return f"@{self.variable}"
        return f"@{self.variable}[" + ",".join(f"{k}={v}" for k, v in self.options) + "]"


@dataclass(frozen=True)
class BlockState:
    block: ResourceId
    properties: tuple[tuple[str, str], ...] = ()
    nbt: str | None = None

    def render(self) -> str:
        out = self.block.render()
        if self.properties:
            out += "[" + ",".join(f"{k}={v}" for k, v in self.properties) + "]"
        if self.nbt:
            out += self.nbt
        return out


@dataclass(frozen=True)
class Text:
    value: str
    mode: str = "word"  # "word" | "phrase" | "greedy"

    def render(self) -> str:
        if self.mode == "greedy":
            return self.value
        if self.mode == "word":
            if not _PLAIN_WORD.match(self.value):
                raise ValueError(f"{self.value!r} is not a single unquoted word")
            return self.value
        if _PLAIN_WORD.match(self.value):
            return self.value
        return '"' + self.value.replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass(frozen=True)
class Json:
    value: Any

    def render(self) -> str:
        return json.dumps(self.value, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class Raw:
    """Pre-formatted argument text (e.g. SNBT). Validated like everything else."""

    text: str

    def render(self) -> str:
        if not self.text or "\n" in self.text:
            raise ValueError("raw argument must be one non-empty line")
        return self.text


Segment = Union[Literal, Coordinates, ResourceId, Selector, BlockState, Text, Json, Raw, int, float, bool]


def _num(v: float | int) -> str:
    if isinstance(v, bool):
        raise TypeError("bool is not a number")
    if isinstance(v, float) and v.is_integer():
        return f"{v:.1f}"
    return str(v)


def render_segment(seg: Segment) -> str:
    if isinstance(seg, bool):
        return "true" if seg else "false"
    if isinstance(seg, (int, float)):
        return _num(seg)
    if isinstance(seg, Literal):
        if not seg.value or " " in seg.value:
            raise ValueError(f"invalid literal {seg.value!r}")
        return seg.value
    return seg.render()


@dataclass(frozen=True)
class CommandIR:
    target: VersionRef
    segments: tuple[Segment, ...]
    context: str = "function"  # "function" (mcfunction line) | "chat"
    provenance: dict[str, Any] = field(default_factory=dict, compare=False)

    def render(self) -> str:
        if not self.segments or not isinstance(self.segments[0], Literal):
            raise ValueError("a command starts with its literal name")
        body = " ".join(render_segment(s) for s in self.segments)
        return ("/" + body) if self.context == "chat" else body

    @property
    def name(self) -> str:
        first = self.segments[0]
        assert isinstance(first, Literal)
        return first.value

    def to_json(self) -> dict[str, Any]:
        return {
            "edition": self.target.edition.value,
            "version": self.target.version,
            "context": self.context,
            "rendered": self.render(),
        }


def java(version: str, *segments: Segment, context: str = "function") -> CommandIR:
    return CommandIR(VersionRef(Edition.JAVA, version), tuple(segments), context)
