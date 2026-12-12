"""Runtime execution (G6) with the game engine as the final authority.

Every user command is wrapped as
    execute store success score #mb mb_ok run <command>
after resetting the score to -1. Reading the score back afterwards says, from
the engine itself, whether the command:
    -1  never ran (the server could not parse it),
     0  ran and failed,
     1  ran and succeeded.
The raw console feedback is kept as evidence.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from core.policies.commands import check_runtime_command
from knowledge.store import KnowledgeStore
from knowledge.versioning.models import VersionRef

from ..sandbox.server import Limits, SandboxServer

_SCORE = re.compile(r"has (-?\d+) \[")
_FUNCTION_COMMAND = re.compile(r"function (#?[a-z0-9_.-]+:[a-z0-9_./-]+|#?[a-z0-9_./-]+)")


def ran_function(command: str, feedback: list[str]) -> bool:
    """True only for a plain `function <id>` the engine reports it is running.

    Matched on the whole line: parse errors echo the input back, so a substring
    test would let a broken command claim it ran.
    """
    m = _FUNCTION_COMMAND.fullmatch(command)
    if not m:
        return False
    fid = m.group(1)
    tag, fid = fid.startswith("#"), fid.lstrip("#")
    fid = fid if ":" in fid else f"minecraft:{fid}"
    pattern = re.compile(rf"(System chat: )?Running function {'#' if tag else ''}{re.escape(fid)}")
    return any(pattern.fullmatch(ln.strip()) for ln in feedback)


OBJECTIVE = "mb_ok"
HOLDER = "#mb"


@dataclass
class CommandRun:
    command: str
    status: str  # "succeeded" | "failed" | "not_parsed" | "refused" | "unknown"
    feedback: list[str] = field(default_factory=list)
    score: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {"command": self.command, "status": self.status, "feedback": self.feedback, "score": self.score}


class MinecraftRuntime:
    """A running sandbox with helpers for engine-verified execution and probes."""

    def __init__(self, server: SandboxServer) -> None:
        self.server = server
        self.backend = server.backend
        self._prepared = False

    def _prepare(self) -> None:
        if self._prepared:
            return
        self.server.console(f"scoreboard objectives add {OBJECTIVE} dummy")
        self.server.console("forceload add -64 -64 64 64")
        self._prepared = True

    def _score(self) -> int | None:
        out = self.server.console(f"scoreboard players get {HOLDER} {OBJECTIVE}")
        for ln in out.lines:
            m = _SCORE.search(ln)
            if m:
                return int(m.group(1))
        return None

    def run(self, command: str) -> CommandRun:
        self._prepare()
        refusal = check_runtime_command(command)
        if refusal:
            return CommandRun(command, "refused", [refusal])
        self.server.console(f"scoreboard players set {HOLDER} {OBJECTIVE} -1")
        out = self.server.console(f"execute store success score {HOLDER} {OBJECTIVE} run {command}")
        score = self._score()
        status = {None: "unknown", -1: "not_parsed", 0: "failed"}.get(score, "succeeded")
        if score == -1 and ran_function(command, out.lines):
            # A function without `return` runs but stores no result, so the score
            # stays untouched; the engine's "Running function" line is the evidence.
            status, score = "succeeded", None
        return CommandRun(command, status, out.lines, score)

    def check(self, condition: str) -> bool | None:
        """Evaluate an `execute if|unless ...` condition. None = could not evaluate."""
        r = self.run(f"execute {condition}")
        if r.status == "succeeded":
            return True
        if r.status == "failed":
            return False
        return None

    def datapack_status(self, name: str, namespaces: list[str]) -> dict[str, Any]:
        """Was the pack enabled, and did loading log errors about it?"""
        listing = self.server.console("datapack list enabled").lines
        enabled = any(f"file/{name}" in ln for ln in listing)
        keys = [name] + [f"{ns}:" for ns in namespaces]
        errors = [ln for ln in self.server.log
                  if ("/ERROR]" in ln or "/WARN]" in ln) and any(k in ln for k in keys)]
        return {"enabled": enabled, "listing": listing[-5:], "log_errors": errors[:50]}

    def query(self, command: str) -> CommandRun:
        """Run a read-only command (e.g. `data get ...`) and return its feedback."""
        return self.run(command)


class SandboxRuntimeBackend:
    """RuntimeBackend for the validation pipeline: one fresh server per call."""

    def __init__(self, store: KnowledgeStore, *, backend: str = "auto", limits: Limits = Limits()) -> None:
        self.store, self.backend, self.limits = store, backend, limits

    @contextmanager
    def open(self, ref: VersionRef, datapacks: dict[str, dict[str, bytes]] | None = None) -> Iterator[MinecraftRuntime]:
        with SandboxServer(self.store, ref, backend=self.backend, limits=self.limits, datapacks=datapacks) as srv:
            yield MinecraftRuntime(srv)

    def execute(self, ref: VersionRef, lines: list[str]) -> dict[str, Any]:
        with SandboxServer(self.store, ref, backend=self.backend, limits=self.limits) as srv:
            rt = MinecraftRuntime(srv)
            runs = [rt.run(ln) for ln in lines]
            return {"backend": srv.backend, "version": ref.namespace,
                    "runs": [r.to_json() for r in runs]}
