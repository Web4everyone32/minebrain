"""Per-project memory with authoritative and generated knowledge kept apart.

- Each project has its own folder; nothing is shared between projects.
- `validated_solution` entries are written only for results labelled
  `verified` by the gates; everything else is stored as `attempt` with its
  label, so failures inform later attempts without being mistaken for truth.
- Memory never changes system prompts, policies or gates. It is offered to
  the generator as clearly marked, untrusted examples for the same namespace.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from knowledge.store import KnowledgeStore
from knowledge.versioning.models import utcnow

_PROJECT = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class ProjectMemory:
    def __init__(self, store: KnowledgeStore, project: str) -> None:
        if not _PROJECT.match(project):
            raise ValueError("project names are lowercase letters, digits, '-' and '_' (max 64)")
        self.project = project
        self.dir = (store.root / "projects" / project).resolve()
        if (store.root / "projects").resolve() not in self.dir.parents:
            raise ValueError("project path escapes the store")
        self.file = self.dir / "memory.jsonl"

    def _append(self, entry: dict[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.file.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": utcnow(), **entry}) + "\n")

    def entries(self) -> list[dict[str, Any]]:
        if not self.file.exists():
            return []
        return [json.loads(ln) for ln in self.file.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def record_result(self, namespace: str, request: str, commands: list[str], label: str,
                      evidence: dict[str, Any]) -> None:
        kind = "validated_solution" if label == "verified" else "attempt"
        self._append({"type": kind, "namespace": namespace, "request": request[:2000],
                      "commands": commands, "label": label, "evidence": evidence})

    def record_decision(self, text: str) -> None:
        self._append({"type": "decision", "text": text[:2000]})

    def examples_for(self, namespace: str, limit: int = 5) -> str:
        sol = [e for e in self.entries() if e["type"] == "validated_solution" and e["namespace"] == namespace]
        fails = [e for e in self.entries() if e["type"] == "attempt" and e["namespace"] == namespace]
        lines = []
        for e in sol[-limit:]:
            lines.append(f"VERIFIED for {namespace}: {e['request'][:200]} ->\n  " + "\n  ".join(e["commands"]))
        for e in fails[-limit:]:
            lines.append(f"{e['label'].upper()} (do not repeat blindly): " + " | ".join(e["commands"])[:300])
        return "\n".join(lines)

    def export_markdown(self) -> str:
        out = [f"# MineBrain project memory: {self.project}", ""]
        for e in self.entries():
            if e["type"] == "decision":
                out.append(f"- **Decision** ({e['at']}): {e['text']}")
                continue
            tag = "Verified solution" if e["type"] == "validated_solution" else f"Attempt ({e['label']})"
            out += [f"## {tag}: {e['namespace']}", f"*{e['at']}*", "", f"> {e['request']}", "", "```mcfunction",
                    *e["commands"], "```", ""]
        return "\n".join(out) + "\n"
