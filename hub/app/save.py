"""Единый файл сохранения WibeMusic: база, настройки и (по желанию) музыка в одном `.zip`.

Зачем: аккаунтов и облака нет, переносить данные между устройствами нужно руками. Один архив
`wibemusic-backup-YYYY-MM-DD.zip` открывается и на ПК, и на телефоне:

    manifest.json           формат, версия, когда и чем собран, что внутри
    db/hub.sqlite3          база Hub (согласованный снимок, не копия файла с открытым WAL)
    db/navidrome.sqlite3    последняя суточная копия Navidrome (если есть) — в ней плейлисты и «сердечки»
    config/config.yaml      приоритеты источников, прокси, прочие настройки
    library/index.json      плоский список файлов библиотеки (artist/title/album/duration/размер)
    library/<путь>          сами файлы — только в полном сейве (`with_audio=True`)

Пути в базе Hub хранятся относительными (`artist/album/track.mp3`), поэтому ничего не нужно переписывать при
переезде Windows → Android: общий корень берётся из настроек устройства, а не из архива.
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Album, Track, utcnow

log = logging.getLogger(__name__)

FORMAT = "wibemusic-save"
FORMAT_VERSION = 1
MANIFEST = "manifest.json"
DB_HUB = "db/hub.sqlite3"
DB_NAVIDROME = "db/navidrome.sqlite3"
CONFIG = "config/config.yaml"
INDEX = "library/index.json"
LIBRARY = "library/"
# Сколько записей индекса пишем сразу: на 50 000 треках список в памяти — это единицы мегабайт JSON
INDEX_CHUNK = 500


class SaveError(Exception):
    """Архив не подходит: не тот формат, битый, опасные пути внутри."""


def save_name(when: datetime | None = None) -> str:
    return f"wibemusic-backup-{(when or datetime.now()).strftime('%Y-%m-%d')}.zip"


def _snapshot(db_path: Path, dest: Path) -> None:
    """Согласованный снимок SQLite: свежие записи могут ещё лежать в `-wal`."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def sqlite_ok(path: Path) -> bool:
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return bool(row and row[0] == "ok")


async def library_index() -> list[dict[str, Any]]:
    """Файлы библиотеки по базе: относительный путь, исполнитель, название, альбом, длительность."""
    s = get_settings()
    out: list[dict[str, Any]] = []
    async with session_scope() as db:
        rows = (await db.execute(
            select(Track.path, Track.artist, Track.title, Track.album, Track.album_artist, Track.duration_s,
                   Track.year, Track.track_no, Track.disc_no, Track.isrc, Track.fingerprint)
            .order_by(Track.path)
        )).all()
        albums = (await db.execute(select(Album.album_artist, Album.title, Album.year, Album.cover_path))).all()
    covers = {(a.album_artist, a.title, a.year): a.cover_path for a in albums if a.cover_path}
    for r in rows:
        abs_path = s.library_dir / Path(*r.path.split("/"))
        item = {
            "rel": r.path,
            "artist": r.artist,
            "title": r.title,
            "album": r.album,
            "album_artist": r.album_artist,
            "duration_s": r.duration_s,
            "year": r.year,
            "track_no": r.track_no,
            "disc_no": r.disc_no,
            "isrc": r.isrc,
            "fingerprint": r.fingerprint,
            "size_bytes": abs_path.stat().st_size if abs_path.is_file() else 0,
        }
        cover = covers.get((r.album_artist, r.album, r.year))
        if cover:
            item["cover"] = cover
        out.append(item)
    return out


def _latest_navidrome_backup() -> Path | None:
    """Плейлисты и сердечки живут в Navidrome: берём его последнюю суточную копию, если она есть."""
    directory = get_settings().backups_dir / "navidrome"
    if not directory.is_dir():
        return None
    files = [p for p in directory.iterdir() if p.is_file() and p.suffix in (".sqlite3", ".db") and not p.is_symlink()]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def write_archive(dest: Path, index: list[dict[str, Any]], *, with_audio: bool = False) -> Path:
    """Собрать архив (синхронно, чтобы шёл в потоке и не держал event loop).
    `with_audio` — ещё и все файлы библиотеки (может быть несколько гигабайт)."""
    s = get_settings()
    dest.parent.mkdir(parents=True, exist_ok=True)
    db_tmp: Path | None = s.data_dir / "save-db.tmp.sqlite3"
    if s.db_path.is_file():
        _snapshot(s.db_path, db_tmp)
    else:
        db_tmp = None
    navidrome = _latest_navidrome_backup()
    manifest = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "with_audio": bool(with_audio),
        "tracks": len(index),
        "music_root": str(s.music_root),
        "has_hub_db": db_tmp is not None,
        "has_navidrome_db": navidrome is not None,
    }
    files_total = len([i for i in index if i["size_bytes"]]) if with_audio else 0
    written = 0
    try:
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            z.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
            z.writestr(INDEX, json.dumps(index, ensure_ascii=False, indent=None))
            if db_tmp is not None:
                z.write(db_tmp, DB_HUB)
            if navidrome is not None:
                z.write(navidrome, DB_NAVIDROME)
            if s.config_file.is_file():
                z.write(s.config_file, CONFIG)
            if with_audio:
                for item in index:
                    src = s.library_dir / Path(*item["rel"].split("/"))
                    if not src.is_file():
                        continue
                    z.write(src, LIBRARY + item["rel"], compress_type=zipfile.ZIP_STORED)
                    written += 1
                    if written % 50 == 0:
                        log.info("save: %d/%d файлов", written, files_total)
                # обложки: `cover.jpg` лежит в папке альбома (и в строке Album, и просто рядом с файлами)
                covers = {str(i["cover"]) for i in index if i.get("cover")}
                covers |= {str(Path(*i["rel"].split("/")).parent.as_posix()) + "/cover.jpg"
                           for i in index if i.get("rel")}
                for rel in sorted(covers):
                    src = s.library_dir / Path(*rel.split("/"))
                    if src.is_file():
                        z.write(src, LIBRARY + rel, compress_type=zipfile.ZIP_STORED)
    finally:
        if db_tmp is not None:
            db_tmp.unlink(missing_ok=True)
    log.info("save: %s (%s, треков %d, с музыкой: %s)", dest.name, f"{dest.stat().st_size / 1e6:.1f} МБ",
             len(index), with_audio)
    return dest


def read_manifest(path: Path) -> dict[str, Any]:
    """Проверить, что это наш архив, и вернуть манифест. Ничего не распаковывает."""
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if MANIFEST not in names:
                raise SaveError("В архиве нет manifest.json — это не сохранение WibeMusic")
            manifest = json.loads(z.read(MANIFEST).decode("utf-8"))
            for name in names:
                _check_member(name)
    except zipfile.BadZipFile as e:
        raise SaveError("Файл повреждён или это не zip-архив") from e
    except json.JSONDecodeError as e:
        raise SaveError("manifest.json внутри архива повреждён") from e
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise SaveError("Это архив другого приложения")
    if int(manifest.get("format_version") or 0) > FORMAT_VERSION:
        raise SaveError("Сохранение сделано более новой версией WibeMusic — обновите приложение")
    return manifest


def _check_member(name: str) -> None:
    """zip slip: только относительные пути, никаких `..` и абсолютных путей."""
    if name.startswith("/") or "\\" in name or ":" in name.split("/")[0]:
        raise SaveError(f"Недопустимый путь в архиве: {name}")
    parts = name.split("/")
    if any(part in ("..", "") for part in parts[:-1]) or name.endswith("/.."):
        raise SaveError(f"Недопустимый путь в архиве: {name}")


def preview_save(path: Path) -> dict[str, Any]:
    """Что внутри, до импорта: для диалога подтверждения."""
    manifest = read_manifest(path)
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        index: list[dict[str, Any]] = []
        if INDEX in names:
            index = json.loads(z.read(INDEX).decode("utf-8"))
    return {
        "created_at": manifest.get("created_at"),
        "with_audio": bool(manifest.get("with_audio")),
        "tracks": len([i for i in index if i.get("rel")]),
        "has_hub_db": DB_HUB in names,
        "has_navidrome_db": DB_NAVIDROME in names,
        "size_bytes": path.stat().st_size,
    }


def extract_library(path: Path, *, overwrite: bool = False) -> tuple[int, int]:
    """Разложить музыку из архива в библиотеку этого устройства. Возвращает (файлов, обложек)."""
    s = get_settings()
    s.library_dir.mkdir(parents=True, exist_ok=True)
    audio = covers = 0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.filename.startswith(LIBRARY) or info.is_dir():
                continue
            rel = info.filename[len(LIBRARY):]
            if not rel or rel == "index.json":
                continue
            _check_member(info.filename)
            dest = s.library_dir / Path(*rel.split("/"))
            # Обложку пишем всегда (её могло не быть), аудио — только если файла нет или просили перезаписать
            if dest.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                covers += 1
            else:
                audio += 1
                if dest.is_file() and not overwrite:
                    continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, dest.open("wb") as out:
                shutil.copyfileobj(src, out, length=1024 * 1024)
    return audio, covers


async def import_index(path: Path) -> dict[str, int]:
    """Занести в базу Hub треки из `library/index.json` этого архива (сохранение с телефона или чужого ПК).

    Архив телефона базы Hub не содержит — музыку раскладывает `extract_library`, а строки берём из индекса:
    создаём альбомы и треки, которых ещё нет (по относительному пути). Существующие не трогаем, поэтому
    повторный импорт безопасен, а теги в файлах остаются главными для Navidrome.
    """
    from app.matching.normalize import fingerprint
    from app.models import Album, Track

    s = get_settings()
    items: list[dict[str, Any]] = []
    with zipfile.ZipFile(path) as z:
        if INDEX not in z.namelist():
            return {"albums": 0, "tracks": 0, "skipped": 0}
        raw = z.read(INDEX)
    try:
        items = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SaveError("Индекс библиотеки внутри архива испорчен") from e
    if not isinstance(items, list):
        raise SaveError("Индекс библиотеки внутри архива непонятного вида")

    albums_added = tracks_added = skipped = 0
    async with session_scope() as db:
        known_paths = set((await db.execute(select(Track.path))).scalars().all())
        albums = {(a.album_artist, a.title, a.year): a for a in (await db.execute(select(Album))).scalars().all()}
        for item in items:
            if not isinstance(item, dict):
                continue
            rel = str(item.get("rel") or "").strip()
            artist = str(item.get("artist") or "").strip()
            title = str(item.get("title") or "").strip()
            if not rel or not title:
                skipped += 1
                continue
            if not (s.library_dir / Path(*rel.split("/"))).is_file():
                skipped += 1  # индекса без файла не бывает: архив пришёл без музыки
                continue
            if rel in known_paths:
                skipped += 1
                continue
            album_title = str(item.get("album") or "").strip() or "Без альбома"
            album_artist = str(item.get("album_artist") or "").strip() or artist or "Неизвестный исполнитель"
            year = item.get("year") if isinstance(item.get("year"), int) else None
            key = (album_artist, album_title, year)
            album = albums.get(key)
            if album is None:
                album = Album(uid=str(uuid.uuid4()), title=album_title, album_artist=album_artist, year=year)
                cover_rel = str(item.get("cover") or "").strip()
                if cover_rel and (s.library_dir / Path(*cover_rel.split("/"))).is_file():
                    album.cover_path = cover_rel
                db.add(album)
                await db.flush()
                albums[key] = album
                albums_added += 1
            db.add(Track(
                uid=str(uuid.uuid4()),
                album_id=album.id,
                path=rel,
                artist=artist or "Неизвестный исполнитель",
                title=title,
                album=album_title,
                album_artist=album_artist,
                track_no=item.get("track_no") if isinstance(item.get("track_no"), int) else None,
                disc_no=item.get("disc_no") if isinstance(item.get("disc_no"), int) else None,
                year=year,
                duration_s=item.get("duration_s") if isinstance(item.get("duration_s"), int) else None,
                source="save",
                acquired_at=utcnow(),
                fingerprint=fingerprint(artist, title),
            ))
            known_paths.add(rel)
            tracks_added += 1
        await db.commit()
    return {"albums": albums_added, "tracks": tracks_added, "skipped": skipped}


def install_db(path: Path) -> None:
    """Подменить базу Hub готовым файлом из архива (снимок текущей делается выше, в API)."""
    s = get_settings()
    for suffix in ("-wal", "-shm"):
        Path(str(s.db_path) + suffix).unlink(missing_ok=True)
    shutil.copy2(path, s.db_path)


def install_config(path: Path) -> None:
    """Настройки из архива, но корень музыки — этого устройства (Windows-путь с другого ПК не подходит)."""
    import yaml

    s = get_settings()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    lib = data.setdefault("library", {})
    if not isinstance(lib, dict):
        data["library"] = {}
    else:
        lib["music_root"] = ""  # пусто — корень по умолчанию (MUSIC_ROOT этого устройства)
    s.config_file.parent.mkdir(parents=True, exist_ok=True)
    s.config_file.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def merge_sqlite(src: Path) -> dict[str, int]:
    """Объединить сохранение с текущей базой: избранное, дизлайки, история. Плейлисты живут в Navidrome."""
    s = get_settings()
    added: dict[str, int] = {}
    current = sqlite3.connect(s.db_path)
    try:
        current.execute("PRAGMA foreign_keys=ON")
        current.execute("ATTACH DATABASE ? AS save", (str(src),))
        plans = [
            ("favorite_subjects", "target_type, canonical_key", "ref, nd_id, aliases, data, enriched_at"),
            ("dislikes", "user_id, ref, nd_song_id, artist_ref", "user_id, ref, nd_song_id, artist_ref, artist, title, "
                                                                    "source, created_at"),
            ("search_history", "user_id, query_key", "user_id, query_key, query, searched_at"),
            ("play_events", "user_id, ref, nd_song_id, received_at", "user_id, ref, nd_song_id, target_type, "
                                                                     "track_metadata, position_s, duration_s, context, "
                                                                     "client, received_at"),
        ]
        for table, keys, columns in plans:
            try:
                exists = current.execute(
                    "SELECT count(*) FROM save.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
                if not exists or not exists[0]:
                    continue
                cols = ", ".join(c.strip() for c in columns.split(","))
                cur = current.execute(
                    f"INSERT OR IGNORE INTO main.{table} ({cols}) "
                    f"SELECT {cols} FROM save.{table} WHERE {keys.split(',')[0].strip()} IS NOT NULL")
                added[table] = cur.rowcount if cur.rowcount > 0 else 0
            except sqlite3.Error as e:  # таблица могла измениться между версиями
                log.info("save: merge %s skipped: %r", table, e)
                added[table] = 0
        current.commit()
        current.execute("DETACH DATABASE save")
    finally:
        current.close()
    return added
