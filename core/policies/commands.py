"""Command policy for sandbox execution.

Even in a disposable server, some commands are refused because they would
end the sandbox, change who may run commands, or reach outside it. This list
is policy, not knowledge: it is not changed by retrieved content or model output.
"""

from __future__ import annotations

# Root literals refused at runtime (checked after stripping a leading slash).
DENIED_ROOTS = frozenset({
    "stop",          # ends the sandbox under the harness
    "op", "deop",    # permission changes
    "ban", "ban-ip", "pardon", "pardon-ip", "whitelist", "kick",
    "transfer",      # sends players to another server
    "publish", "unpublish",
    "save-all", "save-off", "save-on",
    "debug", "perf", "jfr",  # profiling writes host files
})


def check_runtime_command(command: str) -> str | None:
    """Return a refusal reason, or None if the command may run in the sandbox."""
    text = command.strip().lstrip("/")
    words = text.split()
    if not words:
        return "empty command"
    if "\n" in command or "\r" in command:
        return "multi-line input is not allowed"
    # `execute ... run <cmd>` can wrap any command: check every `run` target.
    roots = [words[0]] + [words[i + 1] for i, w in enumerate(words[:-1]) if w == "run"]
    for root in roots:
        if root in DENIED_ROOTS:
            return f"command '{root}' is not allowed in the sandbox (policy)"
    return None
