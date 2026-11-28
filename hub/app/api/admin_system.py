"""«Ещё» → «О приложении», «Хранилище», «С телефона»: service endpoints that need the desktop build.

Kept apart from `app.api.system` so health, sharing and the Android update feed stay in one small module.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.system import web_build
from app.auth import admin_user, current_user
from app.config import get_settings
from app.db import get_session
from app.models import User
from app.services import svc
from app.version import built_at, version as app_version

log = logging.getLogger(__name__)
router = APIRouter(tags=["system"])


# --- «О приложении», диагностика и логи (plan 2.4) -------------------------------------------------------------


class AboutOut(BaseModel):
    version: str
    build: str | None = None
    built_at: str | None = None
    desktop: bool = False
    public_url: str = ""
    paths: dict[str, str] = {}


class LogOut(BaseModel):
    name: str
    path: str | None = None
    lines: list[str] = []


@router.get("/api/system/about", response_model=AboutOut)
async def about(user: User = Depends(current_user)):
    """Version and build for everyone; where the files lie and the public address only for an admin."""
    from app import runtime

    s = get_settings()
    state = runtime.read()
    admin = bool(user.is_admin)
    return AboutOut(
        version=app_version(),
        build=web_build(s.static_dir),
        built_at=built_at(),
        desktop=runtime.is_desktop(),
        public_url=state["public_url"] if admin else "",
        paths={"music_root": str(s.music_root), "data_dir": str(s.data_dir), "log_dir": str(s.logs_dir)} if admin else {},
    )


LOG_NAMES = ("hub", "navidrome", "shell")
_SECRET_LINE = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|cookie)\b\s*[:=]\s*\S+")
TAIL_LINES = 200


def _redact(text: str) -> str:
    """A value after a secret-looking key is replaced: no log line carries a password into diagnostics."""
    return _SECRET_LINE.sub(r"\1: ***", text)


def tail_log(name: str, lines: int = TAIL_LINES) -> tuple[Path | None, list[str]]:
    if name not in LOG_NAMES:
        raise HTTPException(404, "Нет такого лога")
    path = get_settings().logs_dir / f"{name}.log"
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 256 * 1024))
            raw = f.read()
    except OSError:
        return None, []
    text = raw.decode("utf-8", errors="replace").splitlines()
    return path, [_redact(line) for line in text[-lines:]]


@router.get("/api/system/logs/{name}", response_model=LogOut)
async def logs(name: str, user: User = Depends(admin_user)):
    path, lines = await asyncio.to_thread(tail_log, name)
    return LogOut(name=name, path=str(path) if path else None, lines=lines)


def _diagnostics() -> str:
    """What support needs, and nothing secret: versions, sources, log tails (redacted)."""
    from app import runtime

    s = get_settings()
    state = runtime.read()
    out = [
        f"WibeMusic {app_version()} (build {web_build(s.static_dir) or 'нет'}, собрано {built_at() or 'неизвестно'})",
        f"desktop={runtime.is_desktop()} lan={state['lan']} public_url={state['public_url'] or '-'}",
        f"music_root={s.music_root} data_dir={s.data_dir}",
        f"sources={json.dumps(svc.health(), ensure_ascii=False)}",
        f"providers={', '.join(sorted(svc.providers)) or '-'}",
    ]
    for name in LOG_NAMES:
        path, lines = tail_log(name)
        if path is None:
            continue
        out += ["", f"--- {name}.log ({path}) ---", *lines]
    return _redact("\n".join(out)) + "\n"


@router.get("/api/system/diagnostics")
async def diagnostics(user: User = Depends(admin_user)):
    text = await asyncio.to_thread(_diagnostics)
    return PlainTextResponse(text, headers={"Content-Disposition": 'attachment; filename="wibemusic-diagnostics.txt"'})


# --- резервные копии: список, «сделать сейчас», восстановление (plan 2.1) ---------------------------------------

BACKUP_NAME = re.compile(r"^(hub|navidrome)-\d{8}(?:-\d{6})?\.sqlite3$")
_restore_lock = asyncio.Lock()


def _backup_dirs() -> list[tuple[str, Path]]:
    root = get_settings().backups_dir
    return [("hub", root / "hub"), ("navidrome", root / "navidrome")]


def _backup_item(kind: str, path: Path) -> dict:
    st = path.stat()
    return {"name": path.name, "kind": kind, "size_bytes": st.st_size,
            "created_at": datetime.fromtimestamp(st.st_mtime).isoformat()}


def _backup_path(name: str) -> tuple[str, Path]:
    """A backup by name, only inside its own folder: no `..`, no absolute paths, no symlinks."""
    match = BACKUP_NAME.fullmatch(name)
    if match is None:
        raise HTTPException(400, "Недопустимое имя копии")
    root = get_settings().backups_dir.resolve()
    for kind, directory in _backup_dirs():
        if kind != match.group(1):
            continue
        path = (directory / name).resolve()
        if path.parent != directory.resolve() or root not in path.parents:
            raise HTTPException(400, "Недопустимое имя копии")
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404, "Копия не найдена")
        return kind, path
    raise HTTPException(404, "Копия не найдена")


def _sqlite_ok(path: Path) -> bool:
    """A copy that is not a readable SQLite database is refused before it replaces the working one."""
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return bool(row and row[0] == "ok" and tables and tables[0] > 0)


@router.get("/api/system/backups")
async def backups_list(user: User = Depends(admin_user)):
    items: list[dict] = []
    for kind, directory in _backup_dirs():
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            if BACKUP_NAME.fullmatch(path.name) and path.is_file() and not path.is_symlink():
                try:
                    items.append(_backup_item(kind, path))
                except OSError:
                    continue
    items.sort(key=lambda i: i["created_at"], reverse=True)
    return {"items": items, "dir": str(get_settings().backups_dir)}


@router.post("/api/system/backups")
async def backups_create(user: User = Depends(admin_user)):
    from app.housekeeping import backup_hub_db

    path = await asyncio.to_thread(backup_hub_db)
    if path is None:
        raise HTTPException(409, "База ещё не создана — копировать нечего")
    return _backup_item("hub", path)


def _snapshot(db_path: Path, dest: Path) -> None:
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def restart_process(delay: float = 0.5) -> None:
    """Exiting is the restart: the desktop launcher starts the Hub again (`desktop/launcher.py`)."""
    time.sleep(delay)
    if os.environ.get("WIBEMUSIC_NO_RESTART") == "1":
        log.warning("restart requested, but WIBEMUSIC_NO_RESTART=1")
        return
    log.info("restarting the Hub process")
    os._exit(0)


class MessageOut(BaseModel):
    ok: bool = True
    message: str


@router.post("/api/system/backups/{name}/restore")
async def backups_restore(name: str, background: BackgroundTasks, user: User = Depends(admin_user)):
    """Replace the Hub database with a copy, then leave: the desktop launcher starts the Hub again."""
    from app import db

    kind, src = _backup_path(name)
    if kind != "hub":
        raise HTTPException(400, "Восстановить можно только базу Hub")
    if not await asyncio.to_thread(_sqlite_ok, src):
        raise HTTPException(400, "Файл копии повреждён или это не база WibeMusic")
    if _restore_lock.locked():
        raise HTTPException(409, "Восстановление уже идёт")
    async with _restore_lock:
        db_path = get_settings().db_path
        if not db_path.is_file():
            raise HTTPException(409, "База ещё не создана")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        snapshot = db_path.parent / f"hub-before-restore-{stamp}.sqlite3"
        try:
            await db.dispose()
            # A consistent copy of what is being replaced, not a bare file copy: recent writes may sit in the WAL.
            await asyncio.to_thread(_snapshot, db_path, snapshot)
            for suffix in ("-wal", "-shm"):
                Path(str(db_path) + suffix).unlink(missing_ok=True)
            await asyncio.to_thread(shutil.copy2, src, db_path)
        except OSError as e:
            log.exception("restore %s failed", name)
            raise HTTPException(500, f"Не удалось восстановить копию: {e}") from e
        log.info("restored hub db from %s; previous state at %s", src, snapshot)
        background.add_task(restart_process)
    return {"ok": True, "message": "База восстановлена. Приложение перезапустится — войдите снова.",
            "previous": str(snapshot)}


@router.post("/api/system/restart", response_model=MessageOut)
async def restart(background: BackgroundTasks, user: User = Depends(admin_user)):
    background.add_task(restart_process)
    return MessageOut(message="Перезапускаем…")

# --- хранилище: где музыка, свои папки, пересканировать (plan 2.3) ---------------------------------------------


class FolderOut(BaseModel):
    path: str
    exists: bool
    bytes: int | None = None


class StorageOut(BaseModel):
    music_root: str
    library_dir: str
    folders: list[FolderOut] = []
    free_bytes: int | None = None
    total_bytes: int | None = None
    library_bytes: int | None = None
    need_restart: bool = False


class StorageIn(BaseModel):
    music_root: str | None = None
    folders: list[str] | None = None


def _dir_bytes(path: Path) -> int:
    total = 0
    try:
        for entry in os.scandir(path):
            try:
                if entry.is_dir(follow_symlinks=False):
                    total += _dir_bytes(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    except OSError:
        pass
    return total


def _storage_snapshot() -> dict:
    s = get_settings()
    root = Path(s.cfg.library.music_root) if s.cfg.library.music_root else s.music_root
    folders = [Path(f) for f in s.cfg.library.folders if str(f).strip()]
    try:
        disk = shutil.disk_usage(root)
    except OSError:
        disk = None
    return {"music_root": str(root), "library_dir": str(root / "library"), "folders": folders, "disk": disk}


def _storage_out(snapshot: dict) -> StorageOut:
    lib = Path(snapshot["library_dir"])
    folders = [FolderOut(path=str(p), exists=p.is_dir(), bytes=_dir_bytes(p) if p.is_dir() else None)
               for p in snapshot["folders"]]
    disk = snapshot["disk"]
    return StorageOut(music_root=snapshot["music_root"], library_dir=snapshot["library_dir"], folders=folders,
                      free_bytes=disk[2] if disk else None, total_bytes=disk[0] if disk else None,
                      library_bytes=_dir_bytes(lib) if lib.is_dir() else None)


@router.get("/api/system/storage", response_model=StorageOut)
async def storage(user: User = Depends(admin_user)):
    return await asyncio.to_thread(lambda: _storage_out(_storage_snapshot()))


def _check_folder(value: str) -> str:
    path = Path(value.strip()).expanduser()
    if not value.strip() or not path.is_absolute():
        raise HTTPException(400, f"Нужен полный путь к папке: {value!r}")
    if not path.is_dir():
        raise HTTPException(400, f"Папки нет: {path}")
    return str(path)


def _check_music_root(value: str) -> str:
    path = Path(value.strip()).expanduser()
    if not value.strip() or not path.is_absolute():
        raise HTTPException(400, "Нужен полный путь к папке музыки")
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".hm-write-test"
        probe.write_bytes(b"")
        probe.unlink(missing_ok=True)
    except OSError as e:
        raise HTTPException(400, f"В эту папку нельзя писать: {e}") from e
    return str(path)


def _write_config(updates: dict[str, dict[str, object]]) -> None:
    """Set `section.key: value` in config.yaml, keeping every other line as it was (like the proxy endpoint)."""
    import yaml

    path = get_settings().config_file
    data: dict = {}
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for section, values in updates.items():
        target = data.setdefault(section, {})
        for key, value in values.items():
            target[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


@router.post("/api/system/storage", response_model=StorageOut)
async def set_storage(body: StorageIn, user: User = Depends(admin_user)):
    s = get_settings()
    updates: dict[str, dict[str, object]] = {}
    if body.music_root is not None:
        updates["library"] = {"music_root": _check_music_root(body.music_root)}
    if body.folders is not None:
        folders = list(dict.fromkeys(_check_folder(f) for f in body.folders if f.strip()))
        updates.setdefault("library", {})["folders"] = folders
    if not updates:
        raise HTTPException(400, "Нечего менять")
    try:
        await asyncio.to_thread(_write_config, updates)
    except OSError as e:
        raise HTTPException(500, f"Не удалось сохранить настройки: {e}") from e
    for key, value in updates["library"].items():
        setattr(s.cfg.library, key, value)
    log.info("storage settings saved: %s (applies on the next start)", updates)
    out = await asyncio.to_thread(lambda: _storage_out(_storage_snapshot()))
    out.need_restart = True
    return out


@router.post("/api/system/library/rescan", response_model=MessageOut)
async def library_rescan(user: User = Depends(admin_user),
                         s: AsyncSession = Depends(get_session, scope="function")):
    from app.jobs.downloads import enqueue_scan
    from app.jobs.queue import notify

    await enqueue_scan(s)
    await s.commit()
    notify()
    return MessageOut(message="Пересканирование запущено")


# --- «С телефона»: LAN-режим и удалённый адрес (plan 2.6, 2.7) --------------------------------------------------


class NetworkOut(BaseModel):
    lan: bool
    public_url: str
    hub_url: str
    lan_url: str | None = None
    admin_user: str
    password_available: bool
    desktop: bool


class NetworkIn(BaseModel):
    lan: bool | None = None
    public_url: str | None = None


class PasswordOut(BaseModel):
    username: str
    password: str


async def _network_state() -> NetworkOut:
    from app import runtime

    state = runtime.read()
    secrets = runtime.read_secrets()
    port = runtime.hub_port()
    ip = runtime.lan_ip()
    return NetworkOut(
        lan=state["lan"], public_url=state["public_url"], hub_url=f"http://localhost:{port}",
        lan_url=f"http://{ip}:{port}" if ip else None,
        admin_user=str(secrets.get("admin_user") or os.environ.get("NAVIDROME_ADMIN_USER", "admin")),
        password_available=bool(secrets.get("admin_password")), desktop=runtime.is_desktop(),
    )


@router.get("/api/system/network", response_model=NetworkOut)
async def network(user: User = Depends(admin_user)):
    return await _network_state()


def _valid_public_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    if any(ch.isspace() for ch in value):
        raise HTTPException(400, "В адресе не должно быть пробелов")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise HTTPException(400, "Адрес должен начинаться с http:// или https://")
    return value


@router.post("/api/system/network", response_model=NetworkOut)
async def set_network(body: NetworkIn, background: BackgroundTasks, user: User = Depends(admin_user)):
    from app import runtime

    changes: dict[str, object] = {}
    if body.lan is not None:
        changes["lan"] = body.lan
    if body.public_url is not None:
        changes["public_url"] = _valid_public_url(body.public_url)
    if not changes:
        raise HTTPException(400, "Нечего менять")
    await asyncio.to_thread(lambda: runtime.write(**changes))
    log.info("network settings saved: %s", changes)
    background.add_task(restart_process)
    return await _network_state()


@router.post("/api/system/network/password", response_model=PasswordOut)
async def network_password(user: User = Depends(admin_user)):
    from app import runtime

    secrets = runtime.read_secrets()
    password = secrets.get("admin_password")
    if not isinstance(password, str) or not password:
        raise HTTPException(404, "Пароль хранится только в настольной сборке")
    return PasswordOut(username=str(secrets.get("admin_user") or "admin"), password=password)
