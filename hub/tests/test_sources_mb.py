"""Управление источниками и второй каталог метаданных.

Что проверяем:
* `GET/POST /api/net/sources` — список источников и каталогов, включение/выключение, порядок, прокси на
  источник, сброс «не отвечает» (всё без перезапуска);
* `search_in_order` — источники опрашиваются одновременно, а ответы отдаются в порядке приоритета;
* MusicBrainz — второй каталог: `mb:` трек находится в поиске и резолвится через обычные источники файлов.
"""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest
import respx

from app.config import AppConfig, ProviderCfg
from app.jobs.downloads import search_in_order
from app.services import svc
from tests.support import FakeProvider, cand

# --- sources API ---------------------------------------------------------------------------------


async def test_sources_list_covers_audio_sources_and_catalogs(hub_env):
    from app.api.net import _sources_state
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        out = _sources_state()
        names = {i.name for i in out.items}
        # подключены все встроенные источники звука, а не часть
        for name in ("hitmoz", "muzofond", "hitmos_fm", "ytdlp", "yt_reupload", "soundcloud", "rutube", "audius",
                     "archive"):
            assert name in names, name
        # каталоги метаданных видны и включены
        assert {i.name for i in out.items if i.kind == "catalog"} >= {"deezer", "musicbrainz"}
        assert out.order[0] == "hitmoz" and "muzofond" in out.order
        hitmoz = next(i for i in out.items if i.name == "hitmoz")
        assert hitmoz.kind == "audio" and hitmoz.enabled and hitmoz.timeout_s > 0


async def test_disabling_a_source_removes_it_from_the_queue(hub_env):
    from app.api.net import SourceIn, SourcesIn, _sources_state, set_sources
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        svc.clear_down()
        await set_sources(SourcesIn(items=[SourceIn(name="hitmoz", enabled=False)]), user=None)
        assert "hitmoz" not in [p.name for p in svc.provider_order(_q())]
        assert any(i.name == "hitmoz" and not i.enabled for i in _sources_state().items)
        await set_sources(SourcesIn(items=[SourceIn(name="hitmoz", enabled=True)]), user=None)
        assert "hitmoz" in [p.name for p in svc.provider_order(_q())]


async def test_source_proxy_is_stored_and_used_by_the_client(hub_env):
    from app import net
    from app.api.net import SourceIn, SourcesIn, set_sources
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        await set_sources(SourcesIn(items=[SourceIn(name="ytdlp", proxy="socks5://127.0.0.1:1080")]), user=None)
        assert net.provider_proxy("ytdlp") == "socks5://127.0.0.1:1080"
        # у остальных источника свой маршрут не появился
        assert net.provider_proxy("hitmoz") is None
        await set_sources(SourcesIn(items=[SourceIn(name="ytdlp", proxy="")]), user=None)
        assert net.provider_proxy("ytdlp") is None


async def test_bad_proxy_is_ignored_and_order_is_applied(hub_env):
    from app.api.net import SourceIn, SourcesIn, set_sources
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        svc.clear_down()  # соседние тесты могли отметить источник «не отвечает»: он идёт в конце очереди
        out = await set_sources(SourcesIn(items=[SourceIn(name="ytdlp", proxy="впн")],
                                          order=["ytdlp", "rutube", "hitmoz"]), user=None)
        assert not any(i.proxy for i in out.items if i.name == "ytdlp")  # мусор не сохранён
        assert out.order[:3] == ["ytdlp", "rutube", "hitmoz"]
        assert [p.name for p in svc.provider_order(_q())][:3] == ["ytdlp", "rutube", "hitmoz"]


async def test_reset_clears_the_down_marks(hub_env):
    from app.api.net import reset_sources
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        svc.mark_down("hitmoz")
        assert svc.is_down("hitmoz") and svc.down_for_s("hitmoz") > 0
        out = await reset_sources(user=None)
        assert not svc.is_down("hitmoz")
        assert all(not i.down for i in out.items)


def _q():
    from app.providers.base import TrackQuery

    return TrackQuery(artist="Кино", title="Группа крови")


# --- параллельный поиск --------------------------------------------------------------------------


class TimedProvider(FakeProvider):
    def __init__(self, name: str, delay: float, **kw):
        super().__init__(name, **kw)
        self.delay = delay
        self.started_at = 0.0

    async def search(self, q, limit=10):
        self.started_at = time.monotonic()
        await asyncio.sleep(self.delay)
        return await super().search(q, limit)


async def test_sources_are_searched_at_the_same_time_but_answered_in_order():
    slow = TimedProvider("slow.test", 0.30, cands=[cand("s", "https://cdn.test/s.mp3", provider="slow.test")])
    fast = TimedProvider("fast.test", 0.01, cands=[cand("f", "https://cdn.test/f.mp3", provider="fast.test")])
    t0 = time.monotonic()
    seen = [(p.name, len(c)) async for p, c, err in search_in_order([slow, fast], _q(), 0)]
    took = time.monotonic() - t0
    # ответы — в порядке приоритета, даже если быстрый источник ответил первым
    assert [name for name, _ in seen] == ["slow.test", "fast.test"]
    # оба стартовали сразу: медленный не задерживает старт быстрого
    assert abs(slow.started_at - fast.started_at) < 0.1
    assert took < 0.6  # это не сумма (0.31) за счёт сна, а максимум в пределах допуска


async def test_sequential_mode_keeps_the_old_behaviour():
    a = TimedProvider("a.test", 0.01, cands=[])
    b = TimedProvider("b.test", 0.01, cands=[])
    names = [p.name async for p, _c, _e in search_in_order([a, b], _q(), 0, parallel=False)]
    assert names == ["a.test", "b.test"] and a.searched == 1 and b.searched == 1


# --- MusicBrainz ---------------------------------------------------------------------------------


MB_RECORDING = {
    "id": "b1a9f0c4-0000-4000-8000-000000000001",
    "title": "Группа крови",
    "length": 289000,
    "artist-credit": [{"name": "Кино", "artist": {"id": "mb-artist-1", "name": "Кино"}}],
    "releases": [{"id": "mb-release-1", "title": "Группа крови", "date": "1988"}],
    "isrcs": ["RUA1D8800001"],
}


@respx.mock
async def test_musicbrainz_recording_has_what_the_providers_need(hub_env):
    from app.catalog.musicbrainz import MusicBrainzClient

    respx.get("https://musicbrainz.org/ws/2/recording/b1a9f0c4-0000-4000-8000-000000000001").mock(
        return_value=httpx.Response(200, json=MB_RECORDING))
    client = MusicBrainzClient(AppConfig().catalog)
    try:
        t = await client.get_recording("b1a9f0c4-0000-4000-8000-000000000001")
    finally:
        await client.aclose()
    assert (t.source, t.ref) == ("mb", "mb:b1a9f0c4-0000-4000-8000-000000000001")
    assert (t.artist, t.title, t.duration_s) == ("Кино", "Группа крови", 289)
    assert t.isrc == "RUA1D8800001"


async def test_musicbrainz_track_is_played_through_the_regular_sources(hub_env, monkeypatch):
    """`mb:` ref не имеет своего файла: Hub строит запрос из метаданных и берёт обычный источник."""
    from app import listen
    from app.catalog.models import CatalogTrack

    class FakeMB:
        async def get_recording(self, id_):
            return CatalogTrack(ref=f"mb:{id_}", source="mb", id=id_, title="Группа крови", artist="Кино",
                                duration_s=289)

    provider = FakeProvider("hitmoz", [cand("1", "https://cdn.test/1.mp3")])
    old_mb, old_providers = svc.musicbrainz, dict(svc.providers)
    svc.musicbrainz = FakeMB()
    svc.providers = {"hitmoz": provider}  # только он: порядок остальных в этом тесте не важен
    monkeypatch.setattr("app.listen._opens", lambda choice: asyncio.sleep(0, result=True))
    try:
        choice = await listen.choose("mb:abc")
        assert choice.kind == "full" and choice.candidate is not None
        assert choice.candidate.provider == "hitmoz"
        assert (choice.artist, choice.title) == ("Кино", "Группа крови")
    finally:
        svc.musicbrainz = old_mb
        svc.providers = old_providers
        await listen.reset()


@pytest.mark.parametrize("enabled", [True, False])
def test_musicbrainz_toggle_in_config(enabled):
    cfg = AppConfig.model_validate({"catalog": {"musicbrainz": enabled}})
    assert cfg.catalog.musicbrainz is enabled
    assert ProviderCfg().proxy == ""  # поле есть у каждого источника


def test_per_source_proxy_defaults_to_the_global_one(hub_env, monkeypatch):
    from app import net

    monkeypatch.setenv("OUTBOUND_PROXY", "http://proxy.test:3128")
    monkeypatch.setenv("OUTBOUND_PROXY_HOSTS", "youtube.com,hitmoz.org")
    # приложение прокси не переопределяло: берём .env (сбрасываем только in-memory выбор из UI)
    monkeypatch.setattr(net, "_proxy", None)
    monkeypatch.setattr(net, "_hosts", None)
    assert net.provider_proxy("ytdlp") == "http://proxy.test:3128"
    assert net.provider_proxy("hitmoz") == "http://proxy.test:3128"
    assert net.provider_proxy("muzofond") is None
