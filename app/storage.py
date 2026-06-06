"""Filesystem operations for browsing and managing stored files.

Every path coming from a request is resolved against a fixed base directory and
validated so a user can never escape their space (no ``..`` traversal, no
absolute paths, no symlink breakout).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


class StorageError(Exception):
    """Raised for invalid paths or disallowed filesystem operations."""


@dataclass(frozen=True)
class Entry:
    name: str
    is_dir: bool
    size: int
    modified: str
    rel_path: str


def _is_safe_name(name: str) -> bool:
    name = name.strip()
    if not name or name in {".", ".."}:
        return False
    if "/" in name or "\\" in name or "\x00" in name:
        return False
    return True


def safe_resolve(base: Path, rel_path: str) -> Path:
    """Resolve ``rel_path`` under ``base``, rejecting any escape attempt."""
    base = base.resolve()
    candidate = (base / rel_path.lstrip("/")).resolve()
    if candidate != base and base not in candidate.parents:
        raise StorageError("Path is outside of the allowed directory.")
    return candidate


def normalize_rel(rel_path: str) -> str:
    """Normalize a request-supplied relative path to a clean POSIX string."""
    parts: list[str] = []
    for part in PurePosixPath(rel_path.strip().lstrip("/")).parts:
        if part in {"", "."}:
            continue
        if part == "..":
            raise StorageError("Parent directory references are not allowed.")
        parts.append(part)
    return "/".join(parts)


def _format_mtime(path: Path) -> str:
    ts = path.stat().st_mtime
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")


def list_directory(base: Path, rel_path: str) -> list[Entry]:
    rel_path = normalize_rel(rel_path)
    target = safe_resolve(base, rel_path)
    if not target.exists():
        raise StorageError("Folder not found.")
    if not target.is_dir():
        raise StorageError("Not a folder.")

    entries: list[Entry] = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if child.name.startswith("."):
            continue
        child_rel = f"{rel_path}/{child.name}".lstrip("/") if rel_path else child.name
        entries.append(
            Entry(
                name=child.name,
                is_dir=child.is_dir(),
                size=child.stat().st_size if child.is_file() else 0,
                modified=_format_mtime(child),
                rel_path=child_rel,
            )
        )
    return entries


def resolve_file_for_download(base: Path, rel_path: str) -> Path:
    rel_path = normalize_rel(rel_path)
    target = safe_resolve(base, rel_path)
    if not target.exists() or not target.is_file():
        raise StorageError("File not found.")
    return target


def create_folder(base: Path, rel_path: str, name: str) -> None:
    if not _is_safe_name(name):
        raise StorageError("Invalid folder name.")
    parent = safe_resolve(base, normalize_rel(rel_path))
    if not parent.is_dir():
        raise StorageError("Destination folder does not exist.")
    new_dir = parent / name.strip()
    if new_dir.exists():
        raise StorageError("A file or folder with that name already exists.")
    new_dir.mkdir()


def prepare_upload_dest(base: Path, rel_path: str, filename: str) -> Path:
    """Validate an upload target and return the destination path to write to."""
    safe_name = Path(filename).name
    if not _is_safe_name(safe_name):
        raise StorageError("Invalid file name.")
    parent = safe_resolve(base, normalize_rel(rel_path))
    if not parent.is_dir():
        raise StorageError("Destination folder does not exist.")
    return parent / safe_name


def save_upload(base: Path, rel_path: str, filename: str, data: bytes) -> None:
    dest = prepare_upload_dest(base, rel_path, filename)
    dest.write_bytes(data)


def delete_entry(base: Path, rel_path: str) -> None:
    rel_path = normalize_rel(rel_path)
    if not rel_path:
        raise StorageError("Cannot delete the root folder.")
    target = safe_resolve(base, rel_path)
    if not target.exists():
        raise StorageError("File or folder not found.")
    if target.is_dir():
        _remove_tree(target)
    else:
        target.unlink()


def rename_entry(base: Path, rel_path: str, new_name: str) -> None:
    if not _is_safe_name(new_name):
        raise StorageError("Invalid name.")
    rel_path = normalize_rel(rel_path)
    if not rel_path:
        raise StorageError("Cannot rename the root folder.")
    target = safe_resolve(base, rel_path)
    if not target.exists():
        raise StorageError("File or folder not found.")
    destination = target.parent / new_name.strip()
    if destination.exists():
        raise StorageError("A file or folder with that name already exists.")
    target.rename(destination)


def _remove_tree(path: Path) -> None:
    for child in path.iterdir():
        if child.is_dir():
            _remove_tree(child)
        else:
            child.unlink()
    path.rmdir()


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"
