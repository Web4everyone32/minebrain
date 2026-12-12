"""Readers for Minecraft (Java) argument types as named in commands.json.

Each reader consumes text from a StringReader and either raises ArgumentError
or returns an ArgOutcome. When a reader can only check the *shape* of a value
(e.g. SNBT or text components whose schema is not in the reports) it says so
via `content_verified=False`; such results never count as statically verified.

Parser names are matched exactly as the target version's report spells them.
Unknown parsers are not guessed at: they are read as one balanced token and
flagged unverified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from .reader import ArgumentError, StringReader
from .registries import RegistryLookup, normalize_id

# Selector variables p/a/r/s/e and the option keys below are stable across
# Java Edition releases since the 1.13 command rewrite (community-documented,
# see docs/architecture/knowledge-sources.md). They are accepted statically;
# runtime validation remains the final authority.
BASE_SELECTOR_VARIABLES = frozenset("parse")
# @n ("nearest entity") is newer and version-dependent. Until its availability
# is confirmed from the target version's release notes or a runtime check, it
# is reported as unverified rather than accepted or rejected.
VERSION_DEPENDENT_SELECTOR_VARIABLES = frozenset("n")
SELECTOR_OPTIONS = frozenset(
    {
        "x", "y", "z", "distance", "dx", "dy", "dz", "x_rotation", "y_rotation",
        "limit", "sort", "level", "gamemode", "name", "team", "type", "tag",
        "nbt", "scores", "advancements", "predicate",
    }
)
SELECTOR_SORTS = frozenset({"nearest", "furthest", "random", "arbitrary"})

_RESOURCE_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789_-.:/")
_UUID = re.compile(r"^[0-9a-fA-F]{1,8}-[0-9a-fA-F]{1,4}-[0-9a-fA-F]{1,4}-[0-9a-fA-F]{1,4}-[0-9a-fA-F]{1,12}$")


@dataclass
class RegistryCheck:
    registry: str
    value: str
    result: str  # "found" | "missing" | "unavailable"
    is_tag: bool = False


@dataclass
class ArgOutcome:
    text: str
    content_verified: bool = True
    notes: list[str] = field(default_factory=list)
    registry_checks: list[RegistryCheck] = field(default_factory=list)
    schema_errors: list[str] = field(default_factory=list)


@dataclass
class ArgContext:
    registries: RegistryLookup


Reader = Callable[[StringReader, dict[str, Any], ArgContext], ArgOutcome]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _slice(r: StringReader, start: int) -> str:
    return r.text[start:r.cursor]


def _token_end(r: StringReader) -> None:
    if r.can_read() and r.peek() != " ":
        raise r.error(f"unexpected trailing characters {r.remaining.split(' ')[0]!r}")


def read_resource_location(r: StringReader) -> str:
    start = r.cursor
    while r.can_read() and r.peek() in _RESOURCE_CHARS:
        r.skip()
    text = _slice(r, start)
    if not text:
        raise r.error("expected a resource location")
    ns, sep, path = text.partition(":")
    if sep and (":" in path or not path):
        r.cursor = start
        raise r.error(f"invalid resource location {text!r}")
    if sep and "/" in ns:
        r.cursor = start
        raise r.error(f"invalid namespace in {text!r}")
    return text


def _check(ctx: ArgContext, registry: str, rid: str, out: ArgOutcome, *, tag: bool = False) -> None:
    reg = ctx.registries
    found = reg.contains_tag(registry, rid) if tag else reg.contains(registry, rid)
    label = "#" + normalize_id(rid) if tag else normalize_id(rid)
    if found is None:
        out.registry_checks.append(RegistryCheck(registry, label, "unavailable", tag))
        out.content_verified = False
        out.notes.append(f"registry {registry} not available for this version; {label} unchecked")
    elif not found:
        # Recorded, not raised: syntax (G4) and registry membership (G5) are
        # reported as separate gates.
        out.registry_checks.append(RegistryCheck(registry, label, "missing", tag))
    else:
        out.registry_checks.append(RegistryCheck(registry, label, "found", tag))


def _check_range(value: float, props: dict[str, Any], r: StringReader, start: int) -> None:
    lo, hi = props.get("min"), props.get("max")
    if lo is not None and value < lo:
        r.cursor = start
        raise r.error(f"value {value} is below the minimum {lo}")
    if hi is not None and value > hi:
        r.cursor = start
        raise r.error(f"value {value} is above the maximum {hi}")


# --------------------------------------------------------------------------
# brigadier primitives
# --------------------------------------------------------------------------
def _bool(r, props, ctx):
    start = r.cursor
    r.read_bool()
    return ArgOutcome(_slice(r, start))


def _integer(r, props, ctx):
    start = r.cursor
    v = r.read_int()
    _check_range(v, props, r, start)
    return ArgOutcome(_slice(r, start))


def _float(r, props, ctx):
    start = r.cursor
    v = r.read_float()
    _check_range(v, props, r, start)
    return ArgOutcome(_slice(r, start))


def _string(r, props, ctx):
    start = r.cursor
    kind = props.get("type", "word")
    if kind == "greedy":
        r.cursor = len(r.text)
    elif kind == "phrase":
        r.read_string()
    else:
        if not r.read_unquoted():
            raise r.error("expected a word")
    return ArgOutcome(_slice(r, start))


# --------------------------------------------------------------------------
# coordinates
# --------------------------------------------------------------------------
def _read_coords(r: StringReader, count: int, *, ints: bool, allow_local: bool) -> str:
    start = r.cursor
    kinds = []
    for i in range(count):
        if i:
            if not r.can_read() or r.peek() != " ":
                raise r.error(f"expected {count} coordinates")
            r.skip()
        if not r.can_read():
            raise r.error(f"expected {count} coordinates")
        c = r.peek()
        if c in "~^":
            if c == "^" and not allow_local:
                raise r.error("local coordinates (^) are not allowed here")
            kinds.append(c)
            r.skip()
            if r.can_read() and r.peek() not in " ":
                r.read_float()
        else:
            kinds.append("abs")
            if ints:
                r.read_int()
            else:
                r.read_float()
    if "^" in kinds and any(k != "^" for k in kinds):
        r.cursor = start
        raise r.error("cannot mix local (^) and world coordinates")
    return _slice(r, start)


def _coords(count: int, ints: bool, allow_local: bool = True) -> Reader:
    def reader(r, props, ctx):
        return ArgOutcome(_read_coords(r, count, ints=ints, allow_local=allow_local))
    return reader


# --------------------------------------------------------------------------
# resource ids and registries
# --------------------------------------------------------------------------
def _resource_location(r, props, ctx):
    start = r.cursor
    read_resource_location(r)
    return ArgOutcome(_slice(r, start))


def _function(r, props, ctx):
    start = r.cursor
    if r.can_read() and r.peek() == "#":
        r.skip()
    read_resource_location(r)
    out = ArgOutcome(_slice(r, start))
    out.content_verified = False
    out.notes.append("function references resolve against loaded datapacks at runtime")
    return out


def _registry_arg(allow_tag: bool, key_only: bool = False) -> Reader:
    def reader(r, props, ctx):
        start = r.cursor
        registry = props.get("registry")
        is_tag = False
        if r.can_read() and r.peek() == "#":
            if not allow_tag:
                raise r.error("tags are not allowed here")
            is_tag = True
            r.skip()
        rid = read_resource_location(r)
        out = ArgOutcome(_slice(r, start))
        if not registry:
            out.content_verified = False
            out.notes.append("report gives no registry for this argument")
            return out
        _check(ctx, registry, rid, out, tag=is_tag)
        return out
    return reader


def _block(allow_tag: bool) -> Reader:
    def reader(r, props, ctx):
        start = r.cursor
        is_tag = False
        if r.can_read() and r.peek() == "#":
            if not allow_tag:
                raise r.error("block tags are not allowed here")
            is_tag = True
            r.skip()
        bid = read_resource_location(r)
        out = ArgOutcome("")
        reg = ctx.registries
        if is_tag:
            _check(ctx, "minecraft:block", bid, out, tag=True)
            known_props = None
        else:
            has = reg.has_block(bid)
            if has is None:
                out.content_verified = False
                out.notes.append("blocks report unavailable; block id unchecked")
                out.registry_checks.append(RegistryCheck("minecraft:block", normalize_id(bid), "unavailable"))
                known_props = None
            elif not has:
                out.registry_checks.append(RegistryCheck("minecraft:block", normalize_id(bid), "missing"))
                known_props = None
            else:
                out.registry_checks.append(RegistryCheck("minecraft:block", normalize_id(bid), "found"))
                known_props = reg.block_properties(bid) or {}
        if r.can_read() and r.peek() == "[":
            r.skip()
            seen: set[str] = set()
            while True:
                r.skip_whitespace()
                if r.can_read() and r.peek() == "]":
                    r.skip()
                    break
                key = r.read_string()
                if not key:
                    raise r.error("expected a block property name")
                r.skip_whitespace()
                r.expect("=")
                r.skip_whitespace()
                val = r.read_string()
                if known_props is not None:
                    if key not in known_props:
                        out.schema_errors.append(f"block {normalize_id(bid)} has no property {key!r}")
                    elif val not in known_props[key]:
                        out.schema_errors.append(
                            f"invalid value {val!r} for property {key!r} of {normalize_id(bid)}"
                            f" (allowed: {', '.join(known_props[key])})")
                if key in seen:
                    raise r.error(f"property {key!r} given twice")
                seen.add(key)
                r.skip_whitespace()
                if r.can_read() and r.peek() == ",":
                    r.skip()
                    continue
                r.expect("]")
                break
        if r.can_read() and r.peek() == "{":
            r.read_balanced()
            out.content_verified = False
            out.notes.append("block entity NBT shape checked only; content needs runtime validation")
        out.text = _slice(r, start)
        return out
    return reader


def _item(predicate: bool) -> Reader:
    def reader(r, props, ctx):
        start = r.cursor
        out = ArgOutcome("")
        if predicate and r.can_read() and r.peek() == "*":
            r.skip()
        else:
            is_tag = False
            if r.can_read() and r.peek() == "#":
                if not predicate:
                    raise r.error("item tags are not allowed here")
                is_tag = True
                r.skip()
            iid = read_resource_location(r)
            _check(ctx, "minecraft:item", iid, out, tag=is_tag)
        while r.can_read() and r.peek() in "[{":
            r.read_balanced()
            out.content_verified = False
            out.notes.append("item components/NBT shape checked only; content needs runtime validation")
        out.text = _slice(r, start)
        return out
    return reader


# --------------------------------------------------------------------------
# entities
# --------------------------------------------------------------------------
def _split_options(body: str, r: StringReader, offset: int) -> list[tuple[str, str]]:
    sub = StringReader(body)
    opts: list[tuple[str, str]] = []
    while True:
        sub.skip_whitespace()
        if not sub.can_read():
            break
        key = sub.read_unquoted()
        if not key:
            raise ArgumentError("expected a selector option name", offset + sub.cursor)
        sub.skip_whitespace()
        if not sub.can_read() or sub.peek() != "=":
            raise ArgumentError(f"expected '=' after selector option {key!r}", offset + sub.cursor)
        sub.skip()
        sub.skip_whitespace()
        vstart = sub.cursor
        if sub.can_read() and sub.peek() == "!":
            sub.skip()
        if sub.can_read() and sub.peek() in "\"'":
            sub.read_quoted()
        else:
            depth = 0
            while sub.can_read():
                c = sub.peek()
                if c in "{[":
                    depth += 1
                elif c in "}]":
                    depth -= 1
                elif c == "," and depth == 0:
                    break
                elif c in "\"'":
                    sub.read_quoted()
                    continue
                sub.skip()
        opts.append((key, body[vstart:sub.cursor].strip()))
        sub.skip_whitespace()
        if sub.can_read():
            if sub.peek() != ",":
                raise ArgumentError("expected ',' between selector options", offset + sub.cursor)
            sub.skip()
    return opts


def read_entity(r: StringReader, props: dict[str, Any], ctx: ArgContext, *, allow_star: bool = False) -> ArgOutcome:
    start = r.cursor
    out = ArgOutcome("")
    single = props.get("amount") == "single"
    players_only = props.get("type") == "players"
    if allow_star and r.can_read() and r.peek() == "*":
        r.skip()
        out.text = "*"
        return out
    if not (r.can_read() and r.peek() == "@"):
        name_start = r.cursor
        while r.can_read() and r.peek() != " ":
            r.skip()
        name = _slice(r, name_start)
        if not name:
            raise r.error("expected a player name, UUID or selector")
        if not (len(name) <= 16 or _UUID.match(name)) and not allow_star:
            r.cursor = name_start
            raise r.error(f"invalid player name or UUID {name!r}")
        out.text = name
        return out
    r.skip()
    if not r.can_read():
        raise r.error("missing selector type")
    var = r.read()
    if var in VERSION_DEPENDENT_SELECTOR_VARIABLES:
        out.content_verified = False
        out.notes.append(f"selector @{var} is version-dependent; availability not confirmed for this version")
    elif var not in BASE_SELECTOR_VARIABLES:
        r.cursor -= 1
        raise r.error(f"unknown selector type @{var}")
    limit_one = var in "prsn"
    is_player_var = var in "par"
    type_player = False
    if r.can_read() and r.peek() == "[":
        bstart = r.cursor
        body = r.read_balanced()
        if not body.endswith("]"):
            r.cursor = bstart
            raise r.error("unterminated selector options")
        for key, val in _split_options(body[1:-1], r, bstart + 1):
            if key not in SELECTOR_OPTIONS:
                r.cursor = bstart
                raise r.error(f"unknown selector option {key!r}")
            if key == "limit":
                try:
                    n = int(val)
                except ValueError:
                    r.cursor = bstart
                    raise r.error(f"invalid limit {val!r}") from None
                if n < 1:
                    r.cursor = bstart
                    raise r.error("limit must be at least 1")
                limit_one = n == 1
            elif key == "sort" and val not in SELECTOR_SORTS:
                r.cursor = bstart
                raise r.error(f"invalid sort {val!r}")
            elif key == "type":
                neg = val.startswith("!")
                tid = val[1:] if neg else val
                is_tag = tid.startswith("#")
                tid = tid[1:] if is_tag else tid
                _check(ctx, "minecraft:entity_type", tid, out, tag=is_tag)
                if not neg and not is_tag and normalize_id(tid) == "minecraft:player":
                    type_player = True
            elif key in {"nbt", "scores", "advancements", "predicate"}:
                out.content_verified = False
                out.notes.append(f"selector option {key} content needs runtime validation")
    if single and not limit_one:
        r.cursor = start
        raise r.error("only one entity is allowed, but the selector allows more than one")
    if players_only and not (is_player_var or type_player):
        r.cursor = start
        raise r.error("only players may be selected here")
    out.text = _slice(r, start)
    return out


def _entity(r, props, ctx):
    return read_entity(r, props, ctx)


def _score_holder(r, props, ctx):
    multiple = props.get("amount", "multiple") == "multiple"
    if not multiple and r.can_read() and r.peek() == "*":
        raise r.error("'*' selects many score holders, but only one is allowed here")
    return read_entity(r, {"amount": props.get("amount", "multiple")}, ctx, allow_star=multiple)


def _game_profile(r, props, ctx):
    return read_entity(r, {"amount": "multiple", "type": "players"}, ctx)


# --------------------------------------------------------------------------
# shape-only readers (schema not available from reports)
# --------------------------------------------------------------------------
def _shape_only(what: str) -> Reader:
    def reader(r, props, ctx):
        start = r.cursor
        r.read_balanced()
        out = ArgOutcome(_slice(r, start), content_verified=False)
        out.notes.append(f"{what}: shape checked only; content needs runtime validation")
        return out
    return reader


def _greedy_shape(what: str) -> Reader:
    def reader(r, props, ctx):
        start = r.cursor
        r.cursor = len(r.text)
        out = ArgOutcome(_slice(r, start), content_verified=False)
        if not out.text:
            raise r.error(f"expected {what}")
        out.notes.append(f"{what}: rest of line taken; content needs runtime validation")
        return out
    return reader



# --------------------------------------------------------------------------
# formats with fixed grammar (fully checkable statically)
# --------------------------------------------------------------------------
def _time(r, props, ctx):
    start = r.cursor
    v = r.read_float()
    if r.can_read() and r.peek() in "dst":
        unit = r.read()
        v *= {"d": 24000, "s": 20, "t": 1}[unit]
    _check_range(round(v), props, r, start)
    return ArgOutcome(_slice(r, start))


def _uuid(r, props, ctx):
    start = r.cursor
    while r.can_read() and r.peek() != " ":
        r.skip()
    text = _slice(r, start)
    if not _UUID.match(text):
        r.cursor = start
        raise r.error(f"invalid UUID {text!r}")
    return ArgOutcome(text)


def _range(ints: bool) -> Reader:
    def reader(r, props, ctx):
        start = r.cursor
        while r.can_read() and r.peek() != " ":
            r.skip()
        text = _slice(r, start)
        lo, sep, hi = text.partition("..")
        conv = int if ints else float
        try:
            vals = [conv(x) for x in (lo, hi) if x]
        except ValueError:
            r.cursor = start
            raise r.error(f"invalid range {text!r}") from None
        if not vals or (not sep and not lo):
            r.cursor = start
            raise r.error(f"invalid range {text!r}")
        if sep and lo and hi and conv(lo) > conv(hi):
            r.cursor = start
            raise r.error(f"range minimum is above maximum in {text!r}")
        return ArgOutcome(text)
    return reader


def _hex_color(r, props, ctx):
    start = r.cursor
    text = r.read_unquoted()
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", text):
        r.cursor = start
        raise r.error(f"invalid hex colour {text!r}")
    return ArgOutcome(text)


def _swizzle(r, props, ctx):
    start = r.cursor
    text = r.read_unquoted()
    if not text or set(text) - set("xyz") or len(set(text)) != len(text):
        r.cursor = start
        raise r.error(f"invalid swizzle {text!r} (use a combination of x, y, z)")
    return ArgOutcome(text)


def _name(what: str) -> Reader:
    """Objective/team names: syntax is checkable; existence is world state."""
    def reader(r, props, ctx):
        start = r.cursor
        if not r.read_unquoted():
            raise r.error(f"expected {what} name")
        out = ArgOutcome(_slice(r, start))
        out.notes.append(f"{what} must exist in the world at runtime")
        return out
    return reader


def _enum_unverified(what: str) -> Reader:
    """Keyword arguments whose allowed values are not in the reports."""
    def reader(r, props, ctx):
        start = r.cursor
        if not r.read_unquoted():
            raise r.error(f"expected {what}")
        out = ArgOutcome(_slice(r, start), content_verified=False)
        out.notes.append(f"{what}: allowed values are not in the server reports; needs runtime validation")
        return out
    return reader


def _id_or_inline(registry: str, what: str) -> Reader:
    """Loot tables, predicates, dialogs, ...: a registry id, or inline SNBT."""
    def reader(r, props, ctx):
        start = r.cursor
        if r.can_read() and r.peek() in "{[":
            r.read_balanced()
            out = ArgOutcome(_slice(r, start), content_verified=False)
            out.notes.append(f"inline {what}: shape checked only; content needs runtime validation")
            return out
        rid = read_resource_location(r)
        out = ArgOutcome(_slice(r, start))
        _check(ctx, registry, rid, out)
        return out
    return reader


def _data_id(folders: list[str], what: str) -> Reader:
    """An id checked against whichever candidate data folder this version ships."""
    def reader(r, props, ctx):
        start = r.cursor
        rid = read_resource_location(r)
        out = ArgOutcome(_slice(r, start))
        found, folder = ctx.registries.contains_data(folders, rid)
        label = normalize_id(rid)
        if found is None:
            out.content_verified = False
            out.registry_checks.append(RegistryCheck(f"data:{'|'.join(folders)}", label, "unavailable"))
            out.notes.append(f"no {what} data in this version's index; {label} unchecked")
        else:
            out.registry_checks.append(RegistryCheck(f"data:{folder}", label, "found" if found else "missing"))
        return out
    return reader


def _particle(r, props, ctx):
    start = r.cursor
    pid = read_resource_location(r)
    out = ArgOutcome("")
    _check(ctx, "minecraft:particle_type", pid, out)
    if r.can_read() and r.peek() in "{[":
        r.read_balanced()
        out.content_verified = False
        out.notes.append("particle options: shape checked only; content needs runtime validation")
    out.text = _slice(r, start)
    return out


def _dimension(r, props, ctx):
    start = r.cursor
    read_resource_location(r)
    out = ArgOutcome(_slice(r, start), content_verified=False)
    out.notes.append("dimensions are loaded levels, not listed in the reports; needs runtime validation")
    return out


def _message(r, props, ctx):
    """Free text. Text containing '@' may embed selectors resolved at runtime."""
    start = r.cursor
    r.cursor = len(r.text)
    out = ArgOutcome(_slice(r, start))
    if not out.text:
        raise r.error("expected a message")
    if "@" in out.text:
        out.content_verified = False
        out.notes.append("message contains '@' (possible selector); needs runtime validation")
    return out


READERS: dict[str, Reader] = {
    "brigadier:bool": _bool,
    "brigadier:integer": _integer,
    "brigadier:long": _integer,
    "brigadier:float": _float,
    "brigadier:double": _float,
    "brigadier:string": _string,
    "minecraft:entity": _entity,
    "minecraft:game_profile": _game_profile,
    "minecraft:score_holder": _score_holder,
    "minecraft:block_pos": _coords(3, ints=True),
    "minecraft:column_pos": _coords(2, ints=True),
    "minecraft:vec3": _coords(3, ints=False),
    "minecraft:vec2": _coords(2, ints=False),
    "minecraft:rotation": _coords(2, ints=False, allow_local=False),
    "minecraft:resource_location": _resource_location,
    "minecraft:identifier": _resource_location,
    "minecraft:dimension": _dimension,
    "minecraft:function": _function,
    "minecraft:resource": _registry_arg(allow_tag=False),
    "minecraft:resource_key": _registry_arg(allow_tag=False),
    "minecraft:resource_or_tag": _registry_arg(allow_tag=True),
    "minecraft:resource_or_tag_key": _registry_arg(allow_tag=True),
    "minecraft:block_state": _block(allow_tag=False),
    "minecraft:block_predicate": _block(allow_tag=True),
    "minecraft:item_stack": _item(predicate=False),
    "minecraft:item_predicate": _item(predicate=True),
    "minecraft:nbt_compound_tag": _shape_only("NBT compound"),
    "minecraft:nbt_tag": _shape_only("NBT value"),
    "minecraft:nbt_path": _shape_only("NBT path"),
    "minecraft:component": _shape_only("text component"),
    "minecraft:style": _shape_only("text style"),
    "minecraft:message": _message,
    # Names used by the current report format (seen in Java 26.4)
    "minecraft:bool": _bool,
    "minecraft:integer": _integer,
    "minecraft:long": _integer,
    "minecraft:float": _float,
    "minecraft:double": _float,
    "minecraft:word": lambda r, p, c: _string(r, {"type": "word"}, c),
    "minecraft:quoted_string": lambda r, p, c: _string(r, {"type": "phrase"}, c),
    "minecraft:greedy_string": lambda r, p, c: _string(r, {"type": "greedy"}, c),
    "minecraft:time": _time,
    "minecraft:uuid": _uuid,
    "minecraft:int_range": _range(ints=True),
    "minecraft:float_range": _range(ints=False),
    "minecraft:hex_color": _hex_color,
    "minecraft:swizzle": _swizzle,
    "minecraft:objective": _name("objective"),
    "minecraft:team": _name("team"),
    "minecraft:particle": _particle,
    "minecraft:loot_table": _id_or_inline("minecraft:loot_table", "loot table"),
    "minecraft:loot_predicate": _id_or_inline("minecraft:predicate", "predicate"),
    "minecraft:loot_modifier": _id_or_inline("minecraft:item_modifier", "item modifier"),
    "minecraft:dialog": _id_or_inline("minecraft:dialog", "dialog"),
    "minecraft:feature": _data_id(["worldgen/configured_feature", "worldgen/feature"], "configured feature"),
    "minecraft:gamemode": _enum_unverified("game mode"),
    "minecraft:heightmap": _enum_unverified("heightmap"),
    "minecraft:entity_anchor": _enum_unverified("entity anchor"),
    "minecraft:template_mirror": _enum_unverified("template mirror"),
    "minecraft:template_rotation": _enum_unverified("template rotation"),
    "minecraft:team_color": _enum_unverified("team colour"),
    "minecraft:scoreboard_slot": _enum_unverified("scoreboard slot"),
    "minecraft:swing_animation": _enum_unverified("swing animation"),
    "minecraft:operation": _shape_only("scoreboard operation"),
    "minecraft:objective_criteria": _shape_only("objective criteria"),
    "minecraft:item_slot": _shape_only("item slot"),
    "minecraft:resource_selector": _shape_only("resource selector"),
    "minecraft:slot_source": _shape_only("slot source"),
    "minecraft:context_int_provider": _shape_only("int provider"),
    "minecraft:context_float_provider": _shape_only("float provider"),
    # Names used by older report formats (seen in Java 1.21.4)
    "minecraft:angle": _coords(1, ints=False, allow_local=False),
    "minecraft:color": _enum_unverified("colour"),
    "minecraft:item_slots": _shape_only("item slots"),
}


def read_argument(parser: str, r: StringReader, props: dict[str, Any], ctx: ArgContext) -> ArgOutcome:
    reader = READERS.get(parser)
    if reader is None:
        start = r.cursor
        r.read_balanced()
        out = ArgOutcome(_slice(r, start), content_verified=False)
        out.notes.append(f"no static reader for argument type {parser}; needs runtime validation")
        return out
    out = reader(r, props, ctx)
    return out
