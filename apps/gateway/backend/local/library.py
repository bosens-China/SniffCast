"""Local-only share administration and scoped media discovery."""

from __future__ import annotations

import os
import stat
import sys
import threading
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, Field

from backend.core.http import MIME_MAP
from backend.core.storage import DATA_DIR, read_json, write_json_atomic

CONFIG = DATA_DIR / "media_shares.json"
LOCK = threading.Lock()
MEDIA_TYPES = {ext: mime for ext, mime in MIME_MAP.items() if mime.startswith(("audio/", "video/"))}
MEDIA_TYPES.update(
    {
        ".wav": "audio/wav",
        ".aac": "audio/aac",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".opus": "audio/ogg",
        ".mpeg": "video/mpeg",
        ".mpg": "video/mpeg",
        ".m2ts": "video/mp2t",
        ".wmv": "video/x-ms-wmv",
        ".wma": "audio/x-ms-wma",
        ".3gp": "video/3gpp",
    }
)


def library_locations(description: Path) -> list[Path]:
    """Read additional local file URLs. The default known folders come from the registry."""
    try:
        if description.stat().st_size > 1024 * 1024:
            return []
        elements = ET.parse(description).findall(".//{*}simpleLocation/{*}url")
        paths = []
        for element in elements:
            url = urlsplit(element.text or "")
            if url.scheme != "file" or url.netloc or url.path.startswith("//"):
                continue
            raw = unquote(url.path)
            if raw.startswith("/") and raw[2:3] == ":":
                raw = raw[1:]
            path = Path(raw)
            if path.is_absolute() and not path.drive.startswith("\\") and path != path.parent:
                paths.append(path)
        return paths
    except (OSError, ValueError, ET.ParseError):
        return []


def system_folders() -> list[dict[str, str]]:
    locations = {
        "视频": Path.home() / ("Movies" if sys.platform == "darwin" else "Videos"),
        "音乐": Path.home() / "Music",
    }
    if sys.platform == "win32":
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                for label, name in (("视频", "My Video"), ("音乐", "My Music")):
                    try:
                        locations[label] = Path(os.path.expandvars(winreg.QueryValueEx(handle, name)[0]))
                    except OSError:
                        continue
        except OSError:
            pass
    choices = {path: name for name, path in locations.items()}
    if sys.platform == "win32" and os.getenv("APPDATA"):
        folder = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Libraries"
        for library in ("Videos", "Music"):
            for path in library_locations(folder / f"{library}.library-ms"):
                choices.setdefault(path, path.name)
    return [
        {"name": name, "path": str(path)}
        for path, name in choices.items()
        if path.is_absolute() and not path.drive.startswith("\\") and path.is_dir()
    ]


def shares() -> dict[str, str]:
    data = read_json(CONFIG, {})
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items() if isinstance(value, str) and Path(value).is_absolute()}


def update_share(action: str, value: str) -> None:
    with LOCK:
        roots = shares()
        if action == "remove":
            roots.pop(value, None)
        else:
            path = Path(value.strip().strip('"'))
            if not path.is_absolute() or path.drive.startswith("\\"):
                raise HTTPException(400, "请输入电脑上的完整文件夹路径")
            try:
                path = path.resolve(strict=True)
                if not path.is_dir() or path == path.parent or path.drive.startswith("\\"):
                    raise ValueError
            except (OSError, ValueError, RuntimeError):
                raise HTTPException(400, "请选择可读取的本地文件夹，不能共享整个磁盘")
            if path not in map(Path, roots.values()):
                if len(roots) >= 80:
                    raise HTTPException(400, "最多可共享 80 个文件夹")
                roots[uuid.uuid4().hex] = str(path)
        try:
            write_json_atomic(CONFIG, roots)
        except OSError:
            raise HTTPException(500, "无法保存共享设置，请检查网关数据目录")


def visible(path: Path) -> bool:
    if path.name.startswith(".") or any(c in path.name for c in (":", "\\", "\0")):
        return False
    info = path.lstat()
    flags = getattr(info, "st_file_attributes", 0)
    return not (stat.S_ISLNK(info.st_mode) or flags & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN))


def resolve_entry(key: str, *, folder: bool = False) -> Path:
    root_id, *parts = key.split("/")
    base = shares().get(root_id)
    if not base:
        raise HTTPException(404, "找不到共享目录，请确认电脑仍在共享")
    root = current = Path(base)
    try:
        if root.resolve(strict=True) != root:
            raise ValueError
        for part in parts:
            if not part or part.startswith(".") or "\\" in part or ":" in part or "\0" in part:
                raise ValueError
            current /= part
            if not visible(current):
                raise ValueError
        if not current.resolve(strict=True).is_relative_to(root):
            raise ValueError
        if folder and current.is_dir():
            return current
        if not folder and parts and current.is_file() and current.suffix.lower() in MEDIA_TYPES:
            return current
    except (OSError, ValueError, RuntimeError):
        pass
    raise HTTPException(404, "文件或文件夹不可用，请刷新媒体库")


class Browse(BaseModel):
    folder: str = Field(default="", max_length=4096)
    query: str = Field(default="", max_length=150)
    all_files: bool = False
    sort: Literal["name", "recent", "size"] = "name"
    offset: int = Field(default=0, ge=0)


def browse(req: Browse, admin: bool) -> dict[str, Any]:
    roots = shares()
    query = req.query.strip().casefold()
    recursive = bool(query or req.all_files)
    entries: list[dict[str, Any]] = []
    pending: list[tuple[str, Path]] = []
    skipped = 0
    if recursive:
        for key in roots:
            try:
                pending.append((key, resolve_entry(key, folder=True)))
            except HTTPException:
                skipped += 1
    elif req.folder:
        pending.append((req.folder, resolve_entry(req.folder, folder=True)))
    else:
        for key, location in roots.items():
            entries.append(
                {"id": key, "name": Path(location).name, "kind": "folder", **({"path": location} if admin else {})}
            )

    while pending:
        prefix, directory = pending.pop()
        try:
            if directory.resolve(strict=True) != directory:
                skipped += 1
                continue
            for path in directory.iterdir():
                try:
                    if not visible(path):
                        continue
                    key = f"{prefix}/{path.name}"
                    if path.is_dir():
                        if recursive:
                            pending.append((key, path))
                        else:
                            entries.append({"id": key, "name": path.name, "kind": "folder"})
                        continue
                    mime = MEDIA_TYPES.get(path.suffix.lower())
                    if not mime or query not in path.name.casefold() or not path.is_file():
                        continue
                    info = path.stat()
                    root_id, _, subpath = prefix.partition("/")
                    entries.append(
                        {
                            "id": key,
                            "name": path.name,
                            "kind": mime.split("/")[0],
                            "size": info.st_size,
                            "modified": info.st_mtime,
                            "parent": "/".join(filter(None, (Path(roots[root_id]).name, subpath))),
                        }
                    )
                except OSError:
                    skipped += 1
        except (OSError, RuntimeError):
            skipped += 1
    if roots != shares():
        raise HTTPException(409, "共享目录已更改，请刷新媒体库")
    field = {"size": "size", "recent": "modified"}.get(req.sort, "")
    entries.sort(key=lambda e: (e["kind"] != "folder", -e.get(field, 0), e["name"].casefold(), e["id"]))
    return {
        "items": entries[req.offset : req.offset + 80],
        "total": len(entries),
        "skipped": skipped,
        "admin": admin,
        "suggestions": system_folders() if admin and not req.folder and not recursive else [],
    }
