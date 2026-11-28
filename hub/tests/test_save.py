"""Сохранение в один .zip: экспорт (лёгкий и с музыкой), проверка архива, импорт и объединение.

Проверяем то, что важно при переезде между устройствами: архив валиден, опасные пути отклоняются, музыка
раскладывается в библиотеку нового устройства, пути в базе остаются относительными, «лёгкий» сейв не тащит
аудио, а `merge` добавляет данные, не ломая текущую базу.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy import select

from tests.support import app_client

OK = {"status": "ok", "version": "1.16.1"}


@pytest.fixture
async def app(hub_env, monkeypatch):
    from app.api import admin_system
    from app.main import create_app

    monkeypatch.setenv("WIBEMUSIC_NO_RESTART", "1")
    monkeypatch.setattr(admin_system, "restart_process", lambda delay=0: None)

    def subsonic(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"subsonic-response": {**OK, "user": {"adminRole": True}}})

    application = create_app()
    async with application.router.lifespan_context(application):
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="navidrome.test").mock(side_effect=subsonic)
            yield application


async def add_track(music: Path, artist: str, title: str, audio: bytes = b"ID3\x04\x00" + b"\x00" * 2048,
                    *, liked: bool = False) -> int:
    """Трек в библиотеке: файл на диске + строка в базе (путь относительный, как в реальной жизни)."""
    from app.db import session_scope
    from app.matching.normalize import fingerprint
    from app.models import FavoriteSubject, Track

    rel = f"{artist}/{title}.mp3"
    path = music / "library" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(audio)
    async with session_scope() as s:
        t = Track(uid=str(uuid.uuid4()), path=rel, artist=artist, title=title, album=title, album_artist=artist,
                  duration_s=200, fingerprint=fingerprint(artist, title))
        s.add(t)
        await s.flush()
        if liked:
            s.add(FavoriteSubject(target_type="track", canonical_key=f"{artist}|{title}".casefold(), ref=f"dz:{t.id}"))
        await s.flush()
        return t.id


def names(zip_path: Path) -> set[str]:
    with zipfile.ZipFile(zip_path) as z:
        return set(z.namelist())


# --- экспорт ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_light_save_has_db_config_index_and_no_audio(app, hub_env):
    await add_track(hub_env, "Кино", "Группа крови", liked=True)
    async with app_client(app) as client:
        r = await client.get("/api/system/save/export")
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("application/zip")
        assert "wibemusic-backup-" in r.headers["content-disposition"]
        body = r.content
    assert body[:2] == b"PK"
    tmp = hub_env / "save.zip"
    tmp.write_bytes(body)
    inside = names(tmp)
    assert {"manifest.json", "db/hub.sqlite3", "library/index.json"} <= inside
    assert not [n for n in inside if n.startswith("library/") and n != "library/index.json"]
    with zipfile.ZipFile(tmp) as z:
        manifest = json.loads(z.read("manifest.json"))
        index = json.loads(z.read("library/index.json"))
    assert manifest["format"] == "wibemusic-save" and manifest["format_version"] == 1
    assert manifest["with_audio"] is False and manifest["tracks"] == 1
    assert index[0]["rel"] == "Кино/Группа крови.mp3"  # относительный путь: переезд не ломает его
    assert index[0]["artist"] == "Кино" and index[0]["size_bytes"] > 0


@pytest.mark.asyncio
async def test_full_save_carries_the_music(app, hub_env):
    await add_track(hub_env, "Кино", "Группа крови")
    cover = hub_env / "library" / "Кино" / "cover.jpg"
    cover.write_bytes(b"\xff\xd8\xff\xe0jpeg")
    async with app_client(app) as client:
        r = await client.get("/api/system/save/export", params={"with_audio": True})
        assert r.status_code == 200
        body = r.content
    tmp = hub_env / "full.zip"
    tmp.write_bytes(body)
    inside = names(tmp)
    assert "library/Кино/Группа крови.mp3" in inside
    assert "library/Кино/cover.jpg" in inside
    with zipfile.ZipFile(tmp) as z:
        assert json.loads(z.read("manifest.json"))["with_audio"] is True
        assert z.read("library/Кино/Группа крови.mp3").startswith(b"ID3")


@pytest.mark.asyncio
async def test_export_is_admin_only(app):
    async with app_client(app, login=None) as client:
        assert (await client.get("/api/system/save/export")).status_code == 401


# --- проверка архива -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_preview_tells_what_is_inside(app, hub_env):
    await add_track(hub_env, "Кино", "Группа крови")
    async with app_client(app) as client:
        body = (await client.get("/api/system/save/export")).content
        r = await client.post("/api/system/save/preview", files={"body": ("s.zip", body, "application/zip")})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["tracks"] == 1 and data["has_hub_db"] is True
    assert data["with_audio"] is False and data["size_bytes"] == len(body)


def test_foreign_and_broken_archives_are_refused(tmp_path):
    from app import save as saves

    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip at all")
    with pytest.raises(saves.SaveError):
        saves.read_manifest(broken)

    foreign = tmp_path / "foreign.zip"
    with zipfile.ZipFile(foreign, "w") as z:
        z.writestr("manifest.json", json.dumps({"format": "something-else"}))
    with pytest.raises(saves.SaveError, match="другого приложения"):
        saves.read_manifest(foreign)

    future = tmp_path / "future.zip"
    with zipfile.ZipFile(future, "w") as z:
        z.writestr("manifest.json", json.dumps({"format": "wibemusic-save", "format_version": 99}))
    with pytest.raises(saves.SaveError, match="более новой"):
        saves.read_manifest(future)


def test_zip_slip_and_absolute_paths_are_refused(tmp_path):
    from app import save as saves

    for bad in ("../../etc/passwd", "/etc/passwd", "library/../../x"):
        archive = tmp_path / f"slip-{abs(hash(bad))}.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("manifest.json", json.dumps({"format": "wibemusic-save", "format_version": 1}))
            z.writestr(bad, "boom")
        with pytest.raises(saves.SaveError, match="Недопустимый путь"):
            saves.read_manifest(archive)


# --- импорт --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_full_save_restores_music_and_paths_on_the_new_device(app, hub_env, tmp_path):
    await add_track(hub_env, "Кино", "Группа крови", audio=b"ID3\x04\x00" + b"OLD" * 500)
    async with app_client(app) as client:
        body = (await client.get("/api/system/save/export", params={"with_audio": True})).content
    archive = tmp_path / "wibemusic-backup.zip"
    archive.write_bytes(body)

    # новое устройство: своя библиотека, пустая база (только файл удалён — база та же)
    for f in (hub_env / "library" / "Кино").iterdir():
        f.unlink()
    async with app_client(app) as client:
        r = await client.post("/api/system/save/import", params={"mode": "replace"},
                              files={"body": ("s.zip", body, "application/zip")})
        assert r.status_code == 200, r.text
    restored = hub_env / "library" / "Кино" / "Группа крови.mp3"
    assert restored.is_file() and restored.read_bytes().startswith(b"ID3")

    from sqlalchemy import select

    from app import db
    from app.config import get_settings
    from app.models import Track

    await db.dispose()
    db.init_engine(get_settings().db_path)
    from app.db import session_scope

    async with session_scope() as s:
        rows = (await s.execute(select(Track.path))).scalars().all()
    # путь в базе относительный: подставленный корень библиотеки даёт существующий файл
    assert rows and (get_settings().library_dir / Path(*rows[0].split("/"))).is_file()


@pytest.mark.asyncio
async def test_light_save_keeps_playlists_and_marks_missing_files(app, hub_env, tmp_path):
    """Без музыки: база, лайки и настройки восстановлены, файлов нет — их можно докачать."""
    await add_track(hub_env, "Кино", "Группа крови", liked=True)
    async with app_client(app) as client:
        body = (await client.get("/api/system/save/export")).content
    archive = tmp_path / "light.zip"
    archive.write_bytes(body)
    for f in (hub_env / "library" / "Кино").iterdir():
        f.unlink()

    async with app_client(app) as client:
        r = await client.post("/api/system/save/import", params={"mode": "replace"},
                              files={"body": ("s.zip", body, "application/zip")})
        assert r.status_code == 200, r.text

    from sqlalchemy import select

    from app import db
    from app.config import get_settings
    from app.db import session_scope
    from app.models import FavoriteSubject, Track

    await db.dispose()
    db.init_engine(get_settings().db_path)
    async with session_scope() as s:
        assert (await s.execute(select(Track))).scalars().first() is not None
        assert (await s.execute(select(FavoriteSubject))).scalars().first() is not None
    assert not (get_settings().library_dir / "Кино" / "Группа крови.mp3").exists()  # файла нет — докачается


@pytest.mark.asyncio
async def test_merge_adds_favourites_without_replacing_the_current_database(app, hub_env, tmp_path):
    await add_track(hub_env, "Кино", "Группа крови", liked=True)
    async with app_client(app) as client:
        body = (await client.get("/api/system/save/export")).content
    archive = tmp_path / "merge.zip"
    archive.write_bytes(body)

    # на этом устройстве база уже с другим треком; merge не должен его потерять
    await add_track(hub_env, "Земфира", "Искала")
    async with app_client(app) as client:
        r = await client.post("/api/system/save/import", params={"mode": "merge"},
                              files={"body": ("s.zip", body, "application/zip")})
        assert r.status_code == 200, r.text

    from sqlalchemy import select

    from app.config import get_settings
    from app.db import session_scope
    from app.models import Track

    async with session_scope() as s:
        titles = (await s.execute(select(Track.title))).scalars().all()
    assert set(titles) == {"Группа крови", "Искала"}
    assert get_settings().db_path.is_file()


@pytest.mark.asyncio
async def test_import_of_a_foreign_archive_is_a_clear_error(app, tmp_path):
    junk = io.BytesIO()
    with zipfile.ZipFile(junk, "w") as z:
        z.writestr("readme.txt", "hello")
    async with app_client(app) as client:
        r = await client.post("/api/system/save/import", params={"mode": "replace"},
                              files={"body": ("s.zip", junk.getvalue(), "application/zip")})
    assert r.status_code == 400 and "manifest" in r.json()["detail"]


@pytest.mark.asyncio
async def test_import_rejects_an_empty_upload(app):
    async with app_client(app) as client:
        r = await client.post("/api/system/save/import", files={"body": ("s.zip", b"", "application/zip")})
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_import_is_admin_only(app):
    async with app_client(app, login=None) as client:
        r = await client.post("/api/system/save/import", files={"body": ("s.zip", b"PK", "application/zip")})
    assert r.status_code == 401


def test_config_from_another_device_drops_the_music_root(tmp_path, hub_env, monkeypatch):
    """Windows-путь `B:\\Music` с другого ПК не должен переехать на новое устройство."""
    from app import save as saves
    from app.config import get_settings

    src = tmp_path / "config.yaml"
    src.write_text("library:\n  music_root: 'B:\\\\Music'\nsources:\n  default: [ytdlp]\n", encoding="utf-8")
    saves.install_config(src)
    text = get_settings().config_file.read_text(encoding="utf-8")
    assert "B:\\\\Music" not in text and "music_root: ''" in text
    assert "ytdlp" in text  # остальные настройки сохранены

def phone_archive(tmp_path: Path, *, with_audio: bool = True) -> Path:
    """Архив в формате Android (SavePort): манифест без баз, library/index.json и файлы music/…."""
    dest = tmp_path / "wibemusic-backup-2026-11-28.zip"
    index = [
        {"rel": "Кино/Группа крови/01 - Группа крови.mp3", "ref": "hitmox:12345", "artist": "Кино",
         "title": "Группа крови", "album": "Группа крови", "album_artist": "Кино", "year": 1988,
         "track_no": 1, "duration_s": 245, "size_bytes": 4096, "cover": "Кино/Группа крови/cover.jpg"},
        {"rel": "Кино/Группа крови/02 - Закрой за мной дверь.mp3", "ref": "muzofond:777", "artist": "Кино",
         "title": "Закрой за мной дверь", "album": "Группа крови", "album_artist": "Кино", "year": 1988,
         "track_no": 2, "duration_s": 231},
    ]
    manifest = {"format": "wibemusic-save", "format_version": 1, "source": "android",
                "with_audio": with_audio, "tracks": len(index), "has_hub_db": False, "has_navidrome_db": False}
    with zipfile.ZipFile(dest, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        z.writestr("library/index.json", json.dumps(index, ensure_ascii=False))
        if with_audio:
            for item in index:
                z.writestr("library/" + item["rel"], b"ID3" + bytes([4, 0]) + bytes(2048))
            z.writestr("library/Кино/Группа крови/cover.jpg", bytes([0xFF, 0xD8, 0xFF]))
    return dest


async def test_phone_archive_with_audio_lands_in_the_library(app, hub_env):
    """Сохранение с телефона: файлы в библиотеку, строки — из library/index.json, без правки базы целиком."""
    from app.db import session_scope
    from app.models import Album, Track

    archive = phone_archive(hub_env)
    async with app_client(app) as c:
        with archive.open("rb") as fh:
            r = await c.post("/api/system/save/import?mode=merge", files={"body": ("save.zip", fh, "application/zip")})
    assert r.status_code == 200, r.text
    assert "треков в библиотеке: 2" in r.json()["message"]

    async with session_scope() as s:
        tracks = (await s.execute(select(Track).order_by(Track.track_no))).scalars().all()
        albums = (await s.execute(select(Album))).scalars().all()
    assert [t.path for t in tracks] == ["Кино/Группа крови/01 - Группа крови.mp3",
                                       "Кино/Группа крови/02 - Закрой за мной дверь.mp3"]
    assert [t.title for t in tracks] == ["Группа крови", "Закрой за мной дверь"]
    assert all(t.source == "save" and t.duration_s for t in tracks)
    assert len(albums) == 1 and albums[0].cover_path == "Кино/Группа крови/cover.jpg"
    assert (hub_env / "library" / "Кино" / "Группа крови" / "cover.jpg").is_file()


async def test_phone_archive_imported_twice_does_not_duplicate(app, hub_env):
    from app.db import session_scope
    from app.models import Track

    archive = phone_archive(hub_env)
    for _ in range(2):
        async with app_client(app) as c:
            with archive.open("rb") as fh:
                r = await c.post("/api/system/save/import?mode=merge",
                                 files={"body": ("save.zip", fh, "application/zip")})
        assert r.status_code == 200, r.text
    async with session_scope() as s:
        assert len((await s.execute(select(Track))).scalars().all()) == 2


async def test_light_phone_archive_adds_no_rows(app, hub_env):
    """«Лёгкий» сейв без музыки не создаёт строк: файлов нет, значит и треков нет."""
    from app.db import session_scope
    from app.models import Track

    archive = phone_archive(hub_env, with_audio=False)
    async with app_client(app) as c:
        with archive.open("rb") as fh:
            r = await c.post("/api/system/save/import?mode=merge", files={"body": ("save.zip", fh, "application/zip")})
    assert r.status_code == 200, r.text
    async with session_scope() as s:
        assert (await s.execute(select(Track))).scalars().all() == []
