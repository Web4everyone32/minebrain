"""Disposable vanilla Java servers for runtime validation.

Each `SandboxServer` is one exact version, in its own temporary folder and
world, started from the cached official jar, and deleted afterwards. Commands
go through the server console (stdin) and feedback comes back from its log
(stdout), so the sandbox needs no network port at all.

Backends
- docker (preferred): `docker run -i --network none` with CPU/memory limits,
  the jar mounted read-only, and nothing else from the host.
- local: a plain `java` subprocess in a temp folder. Reduced isolation (no
  network or filesystem confinement beyond the working folder); results are
  labelled with the backend used.

The Minecraft EULA must have been accepted by the user (`minebrain eula accept`)
before any server starts; MineBrain never accepts it on its own.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from knowledge.store import KnowledgeStore, VersionKnowledge
from knowledge.versioning.models import Edition, VersionRef, utcnow

EULA_URL = "https://aka.ms/MinecraftEULA"
_LOG_LINE = re.compile(r"^\[[^\]]*\] \[(?P<thread>[^\]]*)/(?P<level>[A-Z]+)\][^:]*: (?P<msg>.*)$")


class SandboxError(RuntimeError):
    pass


class DatapackRejected(SandboxError):
    """The server refused to start because of the datapack under test."""

    def __init__(self, causes: list[str]) -> None:
        super().__init__("server refused the datapack: " + " | ".join(causes[:4]))
        self.causes = causes


# ------------------------------------------------------------------ EULA
def eula_path(store: KnowledgeStore) -> Path:
    return store.root / "eula.json"


def eula_accepted(store: KnowledgeStore) -> bool:
    p = eula_path(store)
    if not p.exists():
        return os.environ.get("MINEBRAIN_ACCEPT_EULA", "").lower() == "true"
    try:
        return bool(json.loads(p.read_text(encoding="utf-8")).get("accepted"))
    except ValueError:
        return False


def accept_eula(store: KnowledgeStore, how: str) -> Path:
    p = eula_path(store)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"accepted": True, "eula": EULA_URL, "at": utcnow(), "how": how}, indent=2),
                 encoding="utf-8")
    return p


# ------------------------------------------------------------------ limits
_PACK_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 1536
    cpus: float = 2.0
    start_timeout_s: float = 240.0
    command_timeout_s: float = 30.0
    max_commands: int = 2000


SERVER_PROPERTIES = {
    # Isolated, quick to generate, nothing listening outside the sandbox.
    "online-mode": "false",
    "server-ip": "127.0.0.1",
    "enable-rcon": "false",
    "enable-query": "false",
    "level-type": "minecraft:flat",
    "generate-structures": "false",
    "spawn-protection": "0",
    "max-players": "1",
    "view-distance": "4",
    "simulation-distance": "4",
    "sync-chunk-writes": "false",
    "enable-command-block": "true",
    "level-seed": "minebrain",
}


@dataclass
class CommandOutput:
    command: str
    lines: list[str] = field(default_factory=list)


class SandboxServer:
    def __init__(self, store: KnowledgeStore, ref: VersionRef, *, backend: str = "auto",
                 limits: Limits = Limits(), java_cmd: str = "java",
                 datapacks: dict[str, dict[str, bytes]] | None = None) -> None:
        if ref.edition is not Edition.JAVA:
            raise SandboxError("only Java Edition servers are supported")
        if not eula_accepted(store):
            raise SandboxError(f"the Minecraft EULA ({EULA_URL}) has not been accepted; "
                               "run `minebrain eula accept` if you agree to it")
        self.store, self.ref, self.limits, self.java_cmd = store, ref, limits, java_cmd
        vk: VersionKnowledge = store.version(ref)
        _, meta = vk.load("release_metadata")
        self.java_major = (meta.get("javaVersion") or {}).get("majorVersion") or 21
        server = meta.get("server") or {}
        self.jar = store.cache_path("jars") / f"{server.get('sha1', 'missing')}.jar"
        if not self.jar.exists():
            raise SandboxError(f"server jar for {ref} is not cached; run `minebrain ingest java {ref.version} --allow-download`")
        self.backend = self._pick_backend(backend)
        self.workdir: Path | None = None
        self.proc: subprocess.Popen | None = None
        self._lines: queue.Queue[str] = queue.Queue()
        self.log: list[str] = []
        self._marker = itertools.count()
        self._commands = 0
        self.container = f"minebrain-{uuid.uuid4().hex[:12]}"
        self.datapacks = datapacks or {}
        for name, files in self.datapacks.items():
            if not _PACK_NAME.fullmatch(name):
                raise SandboxError(f"invalid datapack folder name {name!r}")
            for rel in files:
                parts = rel.split("/")
                if rel.startswith("/") or "\\" in rel or any(x in ("", ".", "..") for x in parts):
                    raise SandboxError(f"unsafe datapack path {rel!r}")

    # ---------------------------------------------------------- lifecycle
    @staticmethod
    def docker_available() -> bool:
        if not shutil.which("docker"):
            return False
        try:
            r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                               capture_output=True, text=True, timeout=20)
            return r.returncode == 0 and bool(r.stdout.strip())
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _pick_backend(self, backend: str) -> str:
        if backend == "auto":
            return "docker" if self.docker_available() else "local"
        if backend not in ("docker", "local"):
            raise SandboxError(f"unknown backend {backend!r}")
        if backend == "docker" and not self.docker_available():
            raise SandboxError("docker backend requested but the Docker daemon is not reachable")
        return backend

    def _command(self) -> list[str]:
        mem = f"-Xmx{max(512, self.limits.memory_mb - 256)}M"
        if self.backend == "docker":
            assert self.workdir is not None
            return [
                "docker", "run", "-i", "--rm", "--name", self.container,
                "--network", "none",
                f"--memory={self.limits.memory_mb}m", f"--cpus={self.limits.cpus}",
                "--pids-limit=512", "--security-opt=no-new-privileges", "--cap-drop=ALL",
                "-v", f"{self.jar.resolve()}:/opt/minecraft/server.jar:ro",
                "-v", f"{self.workdir.resolve()}:/srv",
                "-w", "/srv",
                f"eclipse-temurin:{self.java_major}-jre",
                "java", mem, "-jar", "/opt/minecraft/server.jar", "nogui",
            ]
        return [self.java_cmd, mem, "-jar", str(self.workdir / "server.jar"), "nogui"]

    def start(self) -> "SandboxServer":
        self.workdir = Path(tempfile.mkdtemp(prefix=f"minebrain-{self.ref.version}-"))
        if self.backend == "local":
            shutil.copy2(self.jar, self.workdir / "server.jar")
        (self.workdir / "eula.txt").write_text(
            f"# accepted by the MineBrain user, see {EULA_URL}\neula=true\n", encoding="utf-8")
        (self.workdir / "server.properties").write_text(
            "".join(f"{k}={v}\n" for k, v in SERVER_PROPERTIES.items()), encoding="utf-8")
        for name, files in self.datapacks.items():
            root = self.workdir / "world" / "datapacks" / name
            for rel, data in files.items():
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        env = {k: v for k, v in os.environ.items()
               if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "JAVA_HOME", "HOME", "USERPROFILE",
                        "DOCKER_HOST", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA")}
        self.proc = subprocess.Popen(
            self._command(), cwd=self.workdir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
        )
        threading.Thread(target=self._pump, daemon=True).start()
        deadline = time.monotonic() + self.limits.start_timeout_s
        while time.monotonic() < deadline:
            line = self._next_line(deadline)
            if line is None:
                break
            if "Done (" in line and "For help" in line:
                return self
            if "FAILED TO BIND" in line or "Exception in server tick loop" in line:
                break
        tail = "\n".join(self.log[-30:])
        rejected = None
        if self.datapacks and any("Failed to load datapacks" in ln for ln in self.log):
            causes = [ln for ln in self.log if ln.startswith("Caused by:") or "Failed to load" in ln]
            rejected = list(dict.fromkeys(causes))[:20]
        self.stop()
        if rejected is not None:
            raise DatapackRejected(rejected)
        raise SandboxError(f"server {self.ref} did not start ({self.backend}):\n{tail}")

    def _pump(self) -> None:
        assert self.proc and self.proc.stdout
        for raw in self.proc.stdout:
            line = raw.rstrip("\r\n")
            self.log.append(line)
            self._lines.put(line)
        self._lines.put("\x00EOF")

    def _next_line(self, deadline: float) -> str | None:
        try:
            line = self._lines.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            return None
        return None if line == "\x00EOF" else line

    def stop(self) -> None:
        try:
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.stdin.write("stop\n")  # type: ignore[union-attr]
                    self.proc.stdin.flush()  # type: ignore[union-attr]
                    self.proc.wait(timeout=60)
                except (OSError, subprocess.TimeoutExpired, ValueError):
                    self.proc.kill()
                    if self.backend == "docker":
                        subprocess.run(["docker", "rm", "-f", self.container], capture_output=True, timeout=60)
        finally:
            if self.workdir and self.workdir.exists():
                shutil.rmtree(self.workdir, ignore_errors=True)

    def __enter__(self) -> "SandboxServer":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    # ---------------------------------------------------------- console
    def console(self, command: str) -> CommandOutput:
        """Run one console command and collect the log lines it produced.

        Console commands run in order on the server thread, so a unique
        marker command sent right after brackets this command's output.
        """
        if not self.proc or self.proc.poll() is not None:
            raise SandboxError("server is not running")
        if "\n" in command or "\r" in command or not command.strip():
            raise SandboxError("console commands must be one non-empty line")
        self._commands += 1
        if self._commands > self.limits.max_commands:
            raise SandboxError("command budget for this sandbox exhausted")
        marker = f"MB-MARK-{next(self._marker)}-{uuid.uuid4().hex[:6]}"
        assert self.proc.stdin
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.write(f"say {marker}\n")
        self.proc.stdin.flush()
        out = CommandOutput(command)
        deadline = time.monotonic() + self.limits.command_timeout_s
        while True:
            line = self._next_line(deadline)
            if line is None:
                raise SandboxError(f"timed out waiting for output of {command!r}")
            if marker in line:
                return out
            m = _LOG_LINE.match(line)
            out.lines.append(m.group("msg") if m else line)
