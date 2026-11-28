"""Semantic search (`GET /api/search/semantic`): the library's tracks closest in meaning to a query.

The model itself is not started here — `EmbedderClient.text` is replaced by a fake that returns keys, and one case
raises `EmbedderDown` to prove a search never fails because the embedder is gone. No ffmpeg, so these run everywhere.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
import respx

from tests.support import FakeDeezer, app_client

OK = {"status": "ok", "version": "1.16.1"}


async def add_track(artist: str, title: str) -> int:
    from app.db import session_scope
    from app.matching.normalize import fingerprint
    from app.models import Track

    async with session_scope() as s:
        t = Track(uid=str(uuid.uuid4()), path=f"{artist}/{title}.mp3", nd_song_id=str(uuid.uuid4())[:8],
                  artist=artist, title=title, album=None, duration_s=245, fingerprint=fingerprint(artist, title))
        s.add(t)
        await s.flush()
        return t.nd_song_id  # what the embedder knows the song by


@pytest.fixture
async def env(hub_env):
    from app.main import create_app
    from app.services import svc

    def nd(request: httpx.Request) -> httpx.Response:
        ep = request.url.path.rsplit("/", 1)[-1]
        body = {"user": {"adminRole": True}} if ep == "getUser" else {}
        return httpx.Response(200, json={"subsonic-response": {**OK, **body}})

    app = create_app()
    async with app.router.lifespan_context(app):
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="navidrome.test").mock(side_effect=nd)
            async with app_client(app) as client:
                svc.deezer = FakeDeezer()
                svc.hitmoz_catalog = None
                yield {"client": client,
                       "zemfira": await add_track("Земфира", "Искала"),
                       "kino": await add_track("Кино", "Группа крови")}


def fake_text(monkeypatch, keys: list[str], *, seen: dict | None = None):
    """`EmbedderClient.text` answering with `keys` (the model's order kept), no network, no model."""
    from app.mixes import embedder

    async def text(self, q, *, limit=20, prefix=None, timeout_s=1.5):
        if seen is not None:
            seen.update(q=q, limit=limit, prefix=prefix)
        return embedder.TextMatches(model="fake", results=[embedder.TextMatch(key=k, sim=0.9 - 0.1 * i)
                                                           for i, k in enumerate(keys)])

    monkeypatch.setattr(embedder.EmbedderClient, "text", text)
    monkeypatch.setattr(embedder, "configured", lambda: True)


@pytest.mark.anyio
async def test_semantic_keeps_the_model_order(env, monkeypatch):
    seen: dict = {}
    fake_text(monkeypatch, [f"nd:{env['zemfira']}", f"nd:{env['kino']}"], seen=seen)
    r = await env["client"].get("/api/search/semantic", params={"q": "грустное и медленное"})
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is True and out["reason"] is None
    assert [t["title"] for t in out["tracks"]] == ["Искала", "Группа крови"]
    assert seen["prefix"] == "nd:"  # catalog refs stay out of a library answer
    assert seen["q"] == "грустное и медленное"


@pytest.mark.anyio
async def test_semantic_skips_keys_the_library_does_not_have(env, monkeypatch):
    fake_text(monkeypatch, ["nd:not-a-song", f"nd:{env['kino']}", "dz:123"])  # a catalog ref and an unknown song
    r = await env["client"].get("/api/search/semantic", params={"q": "рок"})
    out = r.json()
    assert [t["title"] for t in out["tracks"]] == ["Группа крови"]
    assert out["available"] is True


@pytest.mark.anyio
async def test_semantic_without_indexed_songs_says_so(env, monkeypatch):
    fake_text(monkeypatch, ["nd:not-a-song"])
    r = await env["client"].get("/api/search/semantic", params={"q": "рок"})
    assert r.status_code == 200
    out = r.json()
    assert out["tracks"] == [] and out["available"] is True and out["reason"]


@pytest.mark.anyio
async def test_semantic_survives_a_model_that_is_down(env, monkeypatch):
    """The point of the phase: an unavailable model degrades to an empty answer, never to a 5xx."""
    from app.mixes import embedder

    async def down(self, q, *, limit=20, prefix=None, timeout_s=1.5):
        raise embedder.EmbedderDown("/text: ConnectError")

    monkeypatch.setattr(embedder.EmbedderClient, "text", down)
    monkeypatch.setattr(embedder, "configured", lambda: True)
    r = await env["client"].get("/api/search/semantic", params={"q": "грустное"})
    assert r.status_code == 200
    out = r.json()
    assert out["tracks"] == [] and out["available"] is False and "Модель" in out["reason"]


@pytest.mark.anyio
async def test_semantic_not_configured(env, monkeypatch):
    from app.mixes import embedder

    monkeypatch.setattr(embedder, "configured", lambda: False)
    r = await env["client"].get("/api/search/semantic", params={"q": "грустное"})
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is False and "настроен" in out["reason"]


@pytest.mark.anyio
async def test_semantic_library_only_never_touches_the_catalog(env, monkeypatch):
    """A semantic answer comes from the library alone: no Deezer request, no provider scan."""
    from app.services import svc

    async def boom(*a, **kw):
        raise AssertionError("semantic search must not call the catalog")

    fake_text(monkeypatch, [f"nd:{env['kino']}"])
    monkeypatch.setattr(svc.deezer, "search", boom)
    monkeypatch.setattr(svc.deezer, "search_track_page", boom)
    r = await env["client"].get("/api/search/semantic", params={"q": "рок"})
    assert r.status_code == 200 and len(r.json()["tracks"]) == 1


@pytest.mark.anyio
async def test_semantic_parses_the_service_response(env, monkeypatch):
    """The real client against a fake `/text` over HTTP: the wire format (`model`, `results[].key/sim`) and the request
    body (`text`, `limit`, `prefix`) are what the embedder expects."""
    from app.config import get_settings

    seen: dict = {}

    def text(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"model": "clap-fake", "results": [
            {"key": f"nd:{env['kino']}", "sim": 0.42}, {"key": "dz:777", "sim": 0.40}]})

    monkeypatch.setattr(get_settings(), "embedder_url", "http://embedder.test")
    with respx.mock(assert_all_called=True) as mock:
        mock.post("http://embedder.test/text").mock(side_effect=text)
        r = await env["client"].get("/api/search/semantic", params={"q": "рок", "limit": 5})
    out = r.json()
    assert [t["title"] for t in out["tracks"]] == ["Группа крови"]
    assert seen["body"]["prefix"] == "nd:" and seen["body"]["limit"] == 15 and seen["body"]["text"] == "рок"


@pytest.mark.anyio
async def test_healthz_reports_the_capability_only_when_configured(env, monkeypatch):
    from app.mixes import embedder

    monkeypatch.setattr(embedder, "configured", lambda: False)
    caps = (await env["client"].get("/healthz")).json()["capabilities"]
    assert "semantic_search_v1" not in caps
    monkeypatch.setattr(embedder, "configured", lambda: True)
    caps = (await env["client"].get("/healthz")).json()["capabilities"]
    assert "semantic_search_v1" in caps
