"""Version-scoped retrieval over a namespace's own command tree and registries.

Hybrid, in this order (spec section 9):
1. edition/version filter     - only the requested namespace is loaded at all
2. exact keyword match         - command names and registry ids in the request
3. command-tree lookup         - usage lines generated from the version's tree
4. registry lookup             - ids that exist in this version
Semantic vector search (pgvector) is not implemented; nothing here falls back
to another version.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from engine.java.command_tree import CommandTree, Node
from engine.java.registries import RegistryLookup

# Common words mapped to the command names that implement them (hints only:
# a suggested command is used only if it exists in the target version's tree).
_SYNONYMS = {
    "biome": ["fillbiome", "locate", "execute"], "teleport": ["teleport", "tp"], "tp": ["teleport"],
    "spawn": ["summon"], "summon": ["summon"], "give": ["give"], "item": ["give", "item", "clear"],
    "block": ["setblock", "fill", "clone"], "place": ["setblock", "place", "fill"], "fill": ["fill"],
    "score": ["scoreboard"], "scoreboard": ["scoreboard"], "kill": ["kill"], "effect": ["effect"],
    "time": ["time"], "weather": ["weather"], "say": ["say", "tellraw"], "message": ["tellraw", "say"],
    "title": ["title"], "sound": ["playsound"], "particle": ["particle"], "function": ["function", "schedule"],
    "schedule": ["schedule"], "tag": ["tag"], "team": ["team"], "data": ["data"], "nbt": ["data"],
    "enchant": ["enchant"], "xp": ["experience"], "experience": ["experience"], "gamemode": ["gamemode"],
    "gamerule": ["gamerule"], "loot": ["loot"], "advancement": ["advancement"], "attribute": ["attribute"],
    "damage": ["damage"], "structure": ["place", "locate"], "clone": ["clone"], "bossbar": ["bossbar"],
}


def _arg_label(name: str, n: Node) -> str:
    extra = ""
    if n.properties.get("registry"):
        extra = f" {n.properties['registry']}"
    elif n.properties:
        extra = " " + ",".join(f"{k}={v}" for k, v in sorted(n.properties.items()))
    return f"<{name}: {n.parser}{extra}>"


def usage_lines(tree: CommandTree, command: str, *, limit: int = 40, depth: int = 14) -> list[str]:
    """Enumerate complete (executable) paths of one command, Brigadier-style."""
    root = tree.root.children.get(command)
    if root is None:
        return []
    out: list[str] = []

    def walk(node: Node, parts: list[str], d: int) -> None:
        if len(out) >= limit or d > depth:
            return
        label = node.name if node.type == "literal" else _arg_label(node.name, node)
        here = parts + [label]
        if node.executable:
            out.append(" ".join(here))
        if node.redirect is not None or node.implicit_root_redirect:
            target = "<command>" if node.implicit_root_redirect or node.redirect == [] else \
                f"... (continues as `{' '.join(node.redirect)}`)"
            out.append(" ".join(here + [target]))
            return
        for name, child in node.children.items():
            walk(child, here, d + 1)

    walk(root, [], 0)
    return out[:limit]


@dataclass
class RetrievedContext:
    namespace: str
    commands: dict[str, list[str]] = field(default_factory=dict)
    registry_hits: dict[str, list[str]] = field(default_factory=dict)
    sources: list[dict[str, Any]] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"Target: {self.namespace}. Use ONLY the syntax below; it was generated from this "
                 f"version's own server. Anything not listed may not exist in this version."]
        for cmd, usages in self.commands.items():
            lines.append(f"\n## /{cmd}")
            lines += [f"  {u}" for u in usages]
        if self.registry_hits:
            lines.append("\n## Registry ids that exist in this version")
            for reg, ids in self.registry_hits.items():
                lines.append(f"  {reg}: {', '.join(ids[:30])}")
        return "\n".join(lines)


def retrieve(namespace: str, tree: CommandTree, registries: RegistryLookup, request: str, *,
             max_commands: int = 6, extra_commands: list[str] | None = None) -> RetrievedContext:
    words = set(re.findall(r"[a-z_][a-z0-9_:/.-]*", request.lower()))
    available = set(tree.commands())
    wanted: list[str] = []
    for w in sorted(words):
        if w in available and w not in wanted:
            wanted.append(w)
        for syn in _SYNONYMS.get(w.rstrip("s"), []) + _SYNONYMS.get(w, []):
            if syn in available and syn not in wanted:
                wanted.append(syn)
    for c in extra_commands or []:
        if c in available and c not in wanted:
            wanted.append(c)
    ctx = RetrievedContext(namespace)
    for c in wanted[:max_commands]:
        ctx.commands[c] = usage_lines(tree, c)
    # Registry lookup: ids mentioned (with or without namespace), plus a few
    # registries relevant to the request so the generator can pick valid ids.
    for reg in ("minecraft:block", "minecraft:item", "minecraft:entity_type", "minecraft:worldgen/biome",
                "minecraft:mob_effect", "minecraft:enchantment", "minecraft:particle_type"):
        ids = registries.ids(reg)
        if not ids:
            continue
        hits = sorted(i for i in ids if i in words or i.split(":", 1)[1] in words
                      or any(w in i.split(":", 1)[1].split("_") for w in words if len(w) > 3))
        if hits:
            ctx.registry_hits[reg] = hits[:30]
    return ctx
