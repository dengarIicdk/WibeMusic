"""Выгрузка библиотеки страницами: офлайн-каталог на телефоне (`/api/library/bulk`)."""

from __future__ import annotations

import uuid

import httpx
import pytest
import respx
from sqlalchemy import select

from tests.support import ND, app_client


@pytest.fixture
async def env(hub_env):
    from app.main import create_app

    def nd_handler(request: httpx.Request) -> httpx.Response:
        ok = {"status": "ok", "version": "1.16.1"}
        if request.url.path.endswith("getUser"):
            return httpx.Response(200, json={"subsonic-response": {**ok, "user": {"adminRole": True}}})
        return httpx.Response(200, json={"subsonic-response": ok})

    app = create_app()
    async with app.router.lifespan_context(app), respx.mock(assert_all_called=False) as mock:
        mock.route(host=ND.removeprefix("http://")).mock(side_effect=nd_handler)
        async with app_client(app) as client:
            yield {"client": client}


async def _seed(n: int, *, album_tracks: int = 2) -> None:
    from app.db import session_scope
    from app.models import Album, Track

    async with session_scope() as s:
        album = Album(uid=str(uuid.uuid4()), title="Группа крови", album_artist="Кино", year=1988)
        s.add(album)
        await s.flush()
        for i in range(n):
            s.add(Track(uid=str(uuid.uuid4()), path=f"Кино/1988 - Группа крови/{i}.mp3",
                        nd_song_id=f"song{i}", album_id=album.id if i < album_tracks else None,
                        artist="Кино", title=f"Трек {i}", album="Группа крови", duration_s=200 + i,
                        year=1988, track_no=i + 1, fingerprint=f"кино|трек {i}"))


async def test_bulk_lists_every_track_with_stream_refs(env):
    await _seed(5)
    r = await env["client"].get("/api/library/bulk")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 5 and body["offset"] == 0
    items = body["items"]
    assert [t["ref"] for t in items] == [f"nd:song{i}" for i in range(5)]
    first = items[0]
    assert first["artist"] == "Кино" and first["album"] == "Группа крови"
    assert first["duration_s"] == 200 and first["track_no"] == 1
    assert first["album_id"] is not None


async def test_bulk_pages_and_since(env):
    await _seed(5)
    page = (await env["client"].get("/api/library/bulk", params={"offset": 2, "limit": 2})).json()
    assert page["total"] == 5
    assert [t["ref"] for t in page["items"]] == ["nd:song2", "nd:song3"]

    # since = id последнего известного трека: телефон докачивает только новое
    from app.db import session_scope
    from app.models import Track

    async with session_scope() as s:
        ids = (await s.execute(select(Track.id).order_by(Track.id))).scalars().all()
    tail = (await env["client"].get("/api/library/bulk", params={"since": ids[2]})).json()
    assert tail["total"] == 2
    assert [t["ref"] for t in tail["items"]] == ["nd:song3", "nd:song4"]


async def test_bulk_skips_tracks_without_navidrome_id(env):
    from app.db import session_scope
    from app.models import Track

    await _seed(2)
    async with session_scope() as s:
        s.add(Track(uid=str(uuid.uuid4()), path="upload/без-id.mp3", artist="Я", title="Загружено вручную",
                    fingerprint="я|загружено вручную"))
    body = (await env["client"].get("/api/library/bulk")).json()
    assert body["total"] == 2
    assert all(t["ref"].startswith("nd:") for t in body["items"])


async def test_bulk_limits_page_size(env):
    await _seed(3)
    r = await env["client"].get("/api/library/bulk", params={"limit": 5000})
    assert r.status_code == 422  # больше 2000 за раз телефон не просит
