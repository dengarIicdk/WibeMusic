"""Search (app/api/search.py): the library's ranking and typo fallback, the catalog, and the parallel fetch.

The fakes: `FakeDeezer` (one album «Кино — Группа крови», `dz:100`) and a Navidrome that only answers `ping`/`getUser`
— search never talks to it. No ffmpeg is needed, so these tests run everywhere (unlike the search cases of
`test_flow.py`, which need a real mp3).
"""

from __future__ import annotations

import asyncio
import time
import uuid

import httpx
import pytest
import respx

from tests.support import FakeDeezer, app_client

OK = {"status": "ok", "version": "1.16.1"}


async def add_track(artist: str, title: str, *, album: str | None = None, **kw) -> int:
    from app.db import session_scope
    from app.matching.normalize import fingerprint
    from app.models import Track

    async with session_scope() as s:
        t = Track(uid=str(uuid.uuid4()), path=f"{artist}/{title}.mp3", nd_song_id=kw.pop("nd_song_id", None),
                  artist=artist, title=title, album=album, duration_s=245,
                  fingerprint=fingerprint(artist, title), **kw)
        s.add(t)
        await s.flush()
        return t.id


@pytest.fixture
async def env(hub_env):
    from app.main import create_app
    from app.services import svc

    def nd(request: httpx.Request) -> httpx.Response:
        ep = request.url.path.rsplit("/", 1)[-1]
        body = {"user": {"adminRole": True}} if ep == "getUser" else {}
        return httpx.Response(200, json={"subsonic-response": {**OK, **body}})

    app = create_app()
    fake = FakeDeezer()
    async with app.router.lifespan_context(app):
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="navidrome.test").mock(side_effect=nd)
            async with app_client(app) as client:
                svc.deezer = fake
                svc.hitmoz_catalog = None
                await add_track("Кино", "Группа крови", album="Группа крови")
                await add_track("Кино", "Звезда по имени Солнце", album="Звезда по имени Солнце")
                await add_track("Земфира", "Искала", album="Прости меня моя любовь")
                await add_track("Nirvana", "Smells Like Teen Spirit", album="Nevermind")
                yield {"client": client, "fake": fake}


async def test_library_search_folds_cyrillic_case_and_ranks_the_title_first(env):
    c = env["client"]
    # «крови» in another case: SQLite's LIKE folds ASCII only, this goes through the normalized fallback
    r = await c.get("/api/search", params={"q": "крови"})
    assert r.status_code == 200, r.text
    library = r.json()["library"]
    assert [t["title"] for t in library] == ["Группа крови"]
    assert library[0]["nd_song_id"] is None  # no Navidrome id seeded: still a library row

    # the title's own prefix beats every other kind of match
    r = await c.get("/api/search", params={"q": "Звезда"})
    assert [t["title"] for t in r.json()["library"]] == ["Звезда по имени Солнце"]

    # an artist match, with the rest of the catalog in place
    r = await c.get("/api/search", params={"q": "Кино"})
    assert {t["title"] for t in r.json()["library"]} == {"Группа крови", "Звезда по имени Солнце"}


async def test_a_typo_still_finds_the_library_track(env):
    r = await env["client"].get("/api/search", params={"q": "группа крви"})
    assert r.status_code == 200, r.text
    assert [t["title"] for t in r.json()["library"]] == ["Группа крови"]
    # a query with nothing close to it stays empty instead of listing the whole library
    r = await env["client"].get("/api/search", params={"q": "щщщщщ"})
    assert r.json()["library"] == []


async def test_catalog_tracks_and_pages_come_through(env):
    r = await env["client"].get("/api/search", params={"q": "Кино"})
    body = r.json()
    assert body["tracks"], "the catalog's first page is missing"
    assert body["tracks_next"] == 25
    assert body["errors"] == []
    r = await env["client"].get("/api/search/tracks", params={"q": "Кино", "offset": body["tracks_next"]})
    page = r.json()
    assert next(t["ref"] for t in page["tracks"]) == "dz:223"
    assert page["next_offset"] is None


async def test_library_and_catalog_are_fetched_in_parallel(env, monkeypatch):
    """A slow library must not delay the catalog request and vice versa (`asyncio.gather`)."""
    from app.api import search as search_api

    fake = env["fake"]
    original_library = search_api.search_library
    original_search = fake.search
    original_page = fake.search_track_page

    async def slow_library(s, q, limit=20):
        await asyncio.sleep(0.25)
        return await original_library(s, q, limit)

    async def slow_search(*a, **kw):
        await asyncio.sleep(0.25)
        return await original_search(*a, **kw)

    async def slow_page(*a, **kw):
        await asyncio.sleep(0.25)
        return await original_page(*a, **kw)

    monkeypatch.setattr(search_api, "search_library", slow_library)
    monkeypatch.setattr(fake, "search", slow_search)
    monkeypatch.setattr(fake, "search_track_page", slow_page)

    started = time.monotonic()
    r = await env["client"].get("/api/search", params={"q": "Кино"})
    elapsed = time.monotonic() - started
    assert r.status_code == 200, r.text
    assert r.json()["library"] and r.json()["tracks"]
    # in series this is 0.75 s; with a margin for a loaded CI machine the bound is generous
    assert elapsed < 0.55, f"search took {elapsed:.2f}s: the library and the catalog are not parallel"


async def test_a_broken_catalog_does_not_break_the_search(env, monkeypatch):
    fake = env["fake"]

    async def boom(*a, **kw):
        raise httpx.ConnectError("deezer is down")

    monkeypatch.setattr(fake, "search", boom)
    monkeypatch.setattr(fake, "search_track_page", boom)
    r = await env["client"].get("/api/search", params={"q": "Кино"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [t["title"] for t in body["library"]] == ["Группа крови", "Звезда по имени Солнце"]
    assert body["tracks"] == [] and body["errors"] == ["Каталог Deezer недоступен"]


async def test_search_requires_a_query(env):
    assert (await env["client"].get("/api/search", params={"q": " "})).status_code in (200, 422)
    assert (await env["client"].get("/api/search")).status_code == 422


async def test_a_half_typed_word_already_finds_the_track(env):
    """FTS5's last token is a prefix: results keep up with the typing, no scan needed."""
    r = await env["client"].get("/api/search", params={"q": "Групп"})
    assert r.status_code == 200, r.text
    assert [t["title"] for t in r.json()["library"]] == ["Группа крови"]


async def test_the_index_follows_a_changed_track(env):
    """The triggers of the FTS migration: an UPDATE of `tracks` updates the index too."""
    from sqlalchemy import update

    from app.db import session_scope
    from app.models import Track

    async with session_scope() as s:
        await s.execute(update(Track).where(Track.title == "Искала").values(title="Нашла"))
    r = await env["client"].get("/api/search", params={"q": "Нашла"})
    assert [t["title"] for t in r.json()["library"]] == ["Нашла"]
    r = await env["client"].get("/api/search", params={"q": "Искала"})
    assert "Нашла" not in [t["title"] for t in r.json()["library"]]


async def test_the_title_outranks_the_artist(env):
    await add_track("Группа крови", "Песня", album="Сборник")  # the words as an artist name
    r = await env["client"].get("/api/search", params={"q": "Группа крови"})
    titles = [t["title"] for t in r.json()["library"]]
    assert titles[0] == "Группа крови"  # the exact title, not the track of that artist
    assert "Песня" in titles


async def test_suggest_answers_from_the_library_and_the_history(env):
    c = env["client"]
    await c.post("/api/search/history", json={"query": "кино"})
    r = await c.get("/api/search/suggest", params={"q": "Груп"})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, max-age=30"
    assert {"kind": "library", "text": "Группа крови", "ref": None} in r.json()["items"]
    r = await c.get("/api/search/suggest", params={"q": "кин"})
    assert any(i["kind"] == "history" and i["text"] == "кино" for i in r.json()["items"])


async def test_suggest_never_calls_the_catalog(env, monkeypatch):
    """The dropdown is asked for on every keystroke: it must cost no network request."""
    fake = env["fake"]

    async def boom(*a, **kw):
        raise AssertionError("suggest must not call the catalog")

    monkeypatch.setattr(fake, "search", boom)
    monkeypatch.setattr(fake, "search_track_page", boom)
    r = await env["client"].get("/api/search/suggest", params={"q": "груп"})
    assert r.status_code == 200, r.text


async def test_suggest_offers_artists_of_cached_searches(env):
    from app.catalog.cache import cache_set

    # the key the catalog search itself writes for `search("Кино", kinds=("artist", ...))`
    await cache_set("dz:search:artist:12|кино",
                    [{"ref": "dz:1", "source": "dz", "id": "1", "name": "Кино"}], 600)
    r = await env["client"].get("/api/search/suggest", params={"q": "Ки"})
    items = r.json()["items"]
    assert any(i["kind"] == "artist" and i["ref"] == "dz:1" for i in items), items
    assert len(items) <= 8
