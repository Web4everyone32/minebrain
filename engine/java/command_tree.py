"""Walk a version's real command tree (reports/commands.json) to parse a command.

The tree comes from the target server's own data generator, so the set of
commands, literals, argument order and argument types is exactly that
version's. Parsing follows Brigadier's rules:

- tokens are separated by exactly one space;
- if a literal child matches the next word, only that literal is tried;
- otherwise every argument child is tried, in report order;
- a command is complete only if it ends on an executable node;
- a `redirect` continues parsing at the target node's children. A literal with
  no children, no redirect and no command is a redirect to the root (this is
  how the report serialises `execute ... run`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .arguments import ArgContext, ArgOutcome, read_argument
from .reader import ArgumentError, StringReader

MAX_ATTEMPTS = 20_000


@dataclass
class Node:
    name: str
    type: str  # "root" | "literal" | "argument"
    executable: bool
    children: dict[str, "Node"]
    redirect: list[str] | None
    parser: str | None
    properties: dict[str, Any]
    permissions: dict[str, Any] | None = None
    implicit_root_redirect: bool = False


@dataclass
class Step:
    node: str
    type: str
    text: str
    parser: str | None = None
    outcome: ArgOutcome | None = None


@dataclass
class ParseResult:
    ok: bool
    command: str
    steps: list[Step] = field(default_factory=list)
    error: str | None = None
    cursor: int | None = None
    expected: list[str] = field(default_factory=list)

    @property
    def unverified(self) -> list[Step]:
        return [s for s in self.steps if s.outcome and not s.outcome.content_verified]

    @property
    def root(self) -> str | None:
        return self.steps[0].node if self.steps else None


def normalize_argument(raw: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """Read an argument node in either report format.

    - Legacy format: {"parser": "brigadier:integer", "properties": {"min": 0}}
      with entity properties {"amount": "single"|"multiple", "type": "players"|"entities"}.
    - Current format (seen in 26.4): {"argument": {"type": "minecraft:integer", "min": 0}}
      with entity properties {"single_result": bool, "players_only": bool} and
      score holders {"multiple": bool}.

    Properties are mapped to one canonical vocabulary; parser names are kept
    exactly as the report spells them.
    """
    if "argument" in raw:
        arg = dict(raw["argument"])
        parser = arg.pop("type", None)
        props = arg
    else:
        parser = raw.get("parser")
        props = dict(raw.get("properties") or {})
    if "single_result" in props:
        props["amount"] = "single" if props.pop("single_result") else "multiple"
    if "players_only" in props:
        props["type"] = "players" if props.pop("players_only") else "entities"
    if "multiple" in props and isinstance(props["multiple"], bool):
        props["amount"] = "multiple" if props.pop("multiple") else "single"
    return parser, props


def _build(name: str, raw: dict[str, Any]) -> Node:
    children = {k: _build(k, v) for k, v in raw.get("children", {}).items()}
    parser, props = normalize_argument(raw) if raw["type"] == "argument" else (None, {})
    node = Node(
        name=name,
        type=raw["type"],
        executable=bool(raw.get("executable", False)),
        children=children,
        redirect=raw.get("redirect"),
        parser=parser,
        properties=props,
        permissions=raw.get("permissions"),
    )
    if node.type == "literal" and not children and node.redirect is None and not node.executable:
        node.implicit_root_redirect = True
    return node


class CommandTree:
    def __init__(self, raw: dict[str, Any]) -> None:
        if raw.get("type") != "root":
            raise ValueError("commands report must have a root node")
        self.raw = raw
        self.root = _build("", raw)

    def resolve(self, path: list[str]) -> Node:
        node = self.root
        for part in path:
            if part not in node.children:
                raise KeyError(f"redirect path {path} does not exist in the tree")
            node = node.children[part]
        return node

    def commands(self) -> list[str]:
        return sorted(self.root.children)

    def parsers(self) -> set[str]:
        found: set[str] = set()

        def walk(n: Node) -> None:
            if n.parser:
                found.add(n.parser)
            for c in n.children.values():
                walk(c)
        walk(self.root)
        return found

    def arguments_without_parser(self) -> list[str]:
        missing: list[str] = []

        def walk(n: Node, trail: str) -> None:
            if n.type == "argument" and not n.parser:
                missing.append(trail)
            for k, c in n.children.items():
                walk(c, f"{trail} {k}".strip())
        walk(self.root, "")
        return missing

    def check_redirects(self) -> list[str]:
        """Return every redirect that does not resolve (should be empty)."""
        bad: list[str] = []

        def walk(n: Node, trail: str) -> None:
            if n.redirect is not None:
                try:
                    self.resolve(n.redirect)
                except KeyError:
                    bad.append(f"{trail} -> {n.redirect}")
            for k, c in n.children.items():
                walk(c, f"{trail} {k}".strip())
        walk(self.root, "")
        return bad

    # ------------------------------------------------------------------
    def parse(self, command: str, ctx: ArgContext) -> ParseResult:
        if not command:
            return ParseResult(False, command, error="empty command", cursor=0)
        state = {"attempts": 0, "best": None}
        steps: list[Step] = []
        ok = self._parse_children(self.root, command, 0, ctx, steps, state)
        if ok is not None:
            return ParseResult(True, command, steps=ok)
        best = state["best"] or (0, "unknown command", [])
        cursor, msg, expected = best
        return ParseResult(False, command, error=msg, cursor=cursor, expected=sorted(set(expected))[:20])

    def _fail(self, state: dict, cursor: int, msg: str, expected: list[str] | None = None) -> None:
        best = state["best"]
        if best is None or cursor > best[0] or (cursor == best[0] and not best[2] and expected):
            state["best"] = (cursor, msg, expected or [])
        elif cursor == best[0] and expected:
            best[2].extend(expected)

    def _continuation(self, node: Node) -> Node:
        if node.implicit_root_redirect:
            return self.root
        if node.redirect is not None:
            return self.resolve(node.redirect)
        return node

    def _parse_children(self, parent: Node, text: str, pos: int, ctx: ArgContext,
                        steps: list[Step], state: dict) -> list[Step] | None:
        state["attempts"] += 1
        if state["attempts"] > MAX_ATTEMPTS:
            self._fail(state, pos, "command too ambiguous to parse within limits")
            return None
        literals = [c for c in parent.children.values() if c.type == "literal"]
        arguments = [c for c in parent.children.values() if c.type == "argument"]
        word_end = text.find(" ", pos)
        word = text[pos:] if word_end == -1 else text[pos:word_end]
        matched = [c for c in literals if c.name == word]
        candidates = matched if matched else arguments
        if not candidates:
            label = "unknown command" if parent is self.root else "unknown or incomplete argument"
            self._fail(state, pos, f"{label} {word!r}", [c.name for c in literals])
            return None

        for child in candidates:
            if child.type == "literal":
                end = pos + len(child.name)
                step = Step(child.name, "literal", child.name)
            else:
                r = StringReader(text, pos)
                try:
                    outcome = read_argument(child.parser or "", r, child.properties, ctx)
                except ArgumentError as e:
                    cur = e.cursor if e.cursor >= 0 else pos
                    self._fail(state, cur, f"<{child.name}> ({child.parser}): {e.message}")
                    continue
                end = r.cursor
                if end < len(text) and text[end] != " ":
                    self._fail(state, end, f"<{child.name}> ({child.parser}): unexpected "
                               f"characters {text[end:].split(' ')[0]!r}")
                    continue
                step = Step(child.name, "argument", text[pos:end], child.parser, outcome)

            trail = steps + [step]
            if end >= len(text):
                if child.executable:
                    return trail
                nxt = self._continuation(child)
                self._fail(state, end, "incomplete command", [c.name for c in nxt.children.values()
                                                             if c.type == "literal"]
                           or [f"<{c.name}>" for c in nxt.children.values()])
                continue
            # one space, then more tokens
            if end + 1 >= len(text):
                self._fail(state, end + 1, "trailing whitespace / incomplete command")
                continue
            if text[end + 1] == " ":
                self._fail(state, end + 1, "double space between arguments")
                continue
            nxt = self._continuation(child)
            if not nxt.children:
                self._fail(state, end + 1, f"unexpected extra input {text[end + 1:]!r}")
                continue
            result = self._parse_children(nxt, text, end + 1, ctx, trail, state)
            if result is not None:
                return result
        return None
