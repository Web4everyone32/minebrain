"""Datapack model, version-specific layout rules, safe ZIP/folder IO.

Layout rules are read from the target version's own data (the bundled vanilla
datapack index and version.json), never assumed:

- folder names are singular (`function`, `tags/function`) or plural
  (`functions`) depending on how vanilla names its own folders;
- `pack.mcmeta` uses `min_format`/`max_format` when the version has
  major/minor pack versions, else `pack_format`.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from knowledge.store import KnowledgeNotAvailable, VersionKnowledge

NAMESPACE = re.compile(r"[a-z0-9_.-]{1,64}")
RESOURCE_PATH = re.compile(r"[a-z0-9_./-]{1,200}")
PACK_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MAX_FILES, MAX_FILE_BYTES, MAX_TOTAL_BYTES = 2000, 1_000_000, 16_000_000


class DatapackError(ValueError):
    pass


@dataclass(frozen=True)
class Layout:
    version: str
    singular: bool
    pack_meta: dict[str, Any]
    folders: frozenset[str]  # registry folders vanilla ships in this version

    def dir(self, kind: str) -> str:
        """`function`, `recipe`, ... -> the folder name this version uses."""
        return kind if self.singular else kind + "s"

    def tag_dir(self, kind: str) -> str:
        return f"tags/{self.dir(kind)}"


def load_layout(vk: VersionKnowledge) -> Layout:
    if not vk.has("datapack_index") or not vk.has("version_info"):
        raise KnowledgeNotAvailable(f"{vk.ref} has no datapack index or version info; re-ingest it")
    _, index = vk.load("datapack_index")
    _, info = vk.load("version_info")
    files = index.get("files", {}).get("minecraft", [])
    if any(f.startswith("tags/block/") for f in files):
        singular = True
    elif any(f.startswith("tags/blocks/") for f in files):
        singular = False
    else:
        raise KnowledgeNotAvailable(f"{vk.ref}: cannot determine datapack folder naming")
    pv = info.get("pack_version") or {}
    if "data_major" in pv:
        fmt = [pv["data_major"], pv.get("data_minor", 0)]
        meta: dict[str, Any] = {"min_format": fmt, "max_format": fmt}
    elif "data" in pv:
        meta = {"pack_format": pv["data"]}
    else:
        raise KnowledgeNotAvailable(f"{vk.ref}: version.json has no data pack version")
    folders = set()
    for f in files:
        parts = f.split("/")
        if parts[0] in ("tags", "worldgen") and len(parts) > 2:
            folders.add("/".join(parts[:2]))
        elif len(parts) > 1:
            folders.add(parts[0])
    return Layout(vk.ref.version, singular, meta, frozenset(folders))


def check_path(path: str) -> None:
    if not path or path.startswith("/") or "\\" in path or ":" in path or len(path) > 260 \
            or any(p in ("", ".", "..") for p in path.split("/")):
        raise DatapackError(f"unsafe file path {path!r}")


@dataclass
class Datapack:
    name: str
    files: dict[str, bytes] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not PACK_NAME.fullmatch(self.name):
            raise DatapackError(f"invalid pack name {self.name!r}")

    def add(self, path: str, content: str | bytes) -> None:
        check_path(path)
        data = content.encode("utf-8") if isinstance(content, str) else content
        if len(data) > MAX_FILE_BYTES:
            raise DatapackError(f"{path} is larger than {MAX_FILE_BYTES} bytes")
        if len(self.files) >= MAX_FILES:
            raise DatapackError("too many files")
        self.files[path] = data

    def text(self, path: str) -> str:
        try:
            return self.files[path].decode("utf-8")
        except UnicodeDecodeError:
            raise DatapackError(f"{path} is not UTF-8") from None

    def namespaces(self) -> list[str]:
        return sorted({p.split("/")[1] for p in self.files if p.startswith("data/") and p.count("/") >= 2})

    def meta(self) -> dict[str, Any]:
        try:
            meta = json.loads(self.files["pack.mcmeta"])["pack"]
        except (KeyError, ValueError, TypeError):
            raise DatapackError("pack.mcmeta is missing or invalid") from None
        if not isinstance(meta, dict):
            raise DatapackError("pack.mcmeta 'pack' must be an object")
        return meta

    # ------------------------------------------------------------------ IO
    def to_zip(self) -> bytes:
        """Deterministic ZIP with pack.mcmeta at the root."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for path in sorted(self.files):
                info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, self.files[path])
        return buf.getvalue()

    @classmethod
    def from_zip(cls, name: str, data: bytes) -> "Datapack":
        pack = cls(name)
        total = 0
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    total += info.file_size
                    if info.file_size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
                        raise DatapackError("archive is too large when unpacked")
                    pack.add(info.filename, z.read(info))
        except zipfile.BadZipFile:
            raise DatapackError("not a valid ZIP archive") from None
        return pack

    @classmethod
    def from_folder(cls, folder: Path, name: str | None = None) -> "Datapack":
        root = folder.resolve()
        pack = cls(name or root.name)
        total = 0
        for f in sorted(root.rglob("*")):
            if f.is_symlink() or not f.is_file():
                continue
            total += f.stat().st_size
            if total > MAX_TOTAL_BYTES:
                raise DatapackError("folder is too large")
            pack.add(f.relative_to(root).as_posix(), f.read_bytes())
        return pack

    @classmethod
    def load(cls, path: Path) -> "Datapack":
        if path.is_dir():
            return cls.from_folder(path)
        if path.stat().st_size > MAX_TOTAL_BYTES:
            raise DatapackError("archive is too large")
        return cls.from_zip(path.stem, path.read_bytes())
