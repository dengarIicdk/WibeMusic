"""Rutube provider: parsing of a saved API answer + search through respx.

Проверяем именно то, что ломается на живом сервисе: поиск идёт в открытый JSON API, отбрасывает эфиры
и слишком длинные «сборники», а второй `источник - название` разбирается в artist/title.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import respx

from app.config import RutubeCfg, YtdlpCfg
from app.providers.base import TrackQuery
from app.providers.rutube import RutubeProvider, parse_results

FIX = Path(__file__).parent / "fixtures" / "rutube"


def payload() -> dict:
    return json.loads((FIX / "search.json").read_text(encoding="utf-8"))


def test_parses_tracks_and_drops_livestreams_and_long_compilations():
    res = parse_results(payload(), TrackQuery(artist="КИНО", title="Группа крови"), "https://rutube.ru/api",
                        max_duration_s=900)
    # третий результат в фикстуре — 6147-секундный сборник, он отсекается по `max_duration_s`
    assert [c.provider_id for c in res] == [
        "27d9ea7b7eec0ac429b6cc22f8c2268b",
        "1de7867c8f977883d6f9daee66f7211f",
    ]
    first = res[0]
    assert first.provider == "rutube" and first.duration_s == 233
    assert first.page_url == "https://rutube.ru/video/27d9ea7b7eec0ac429b6cc22f8c2268b/"
    assert first.cover_url and first.cover_url.startswith("https://pic.rtbcdn.ru/")
    # «Виктор Цой- Группа крови» -> artist/title по запросу, а не по каналу
    assert first.title == "Группа крови"
    assert first.extra["original_title"] == "Виктор Цой- Группа крови"


def test_long_and_live_rows_are_filtered_out():
    res = parse_results(payload(), TrackQuery(artist="КИНО", title="Лучшие песни"), "https://rutube.ru/api",
                        max_duration_s=900)
    ids = {c.provider_id for c in res}
    assert "live1" not in ids  # прямой эфир
    assert "long1" not in ids  # 6147 с — сборник, не трек


def test_garbage_payload_is_empty():
    assert parse_results(None, TrackQuery(artist="a", title="b"), "https://rutube.ru/api", 900) == []
    assert parse_results({"results": "nope"}, TrackQuery(artist="a", title="b"), "https://rutube.ru/api", 900) == []
    assert parse_results({"results": [{"title": "без id"}]}, TrackQuery(artist="a", title="b"),
                         "https://rutube.ru/api", 900) == []


@respx.mock
async def test_search_goes_through_the_json_api():
    api = "https://rutube.ru/api/search/video/"
    route = respx.get(api).mock(return_value=httpx.Response(200, json=payload()))
    provider = RutubeProvider(RutubeCfg(rate_per_sec=1000), YtdlpCfg())
    try:
        res = await provider.search(TrackQuery(artist="КИНО", title="Группа крови"), limit=5)
        assert len(res) == 2 and route.called
        assert route.calls.last.request.url.params["query"] == "КИНО Группа крови"
    finally:
        await provider.aclose()


@respx.mock
async def test_empty_answer_and_server_errors():
    api = "https://rutube.ru/api/search/video/"
    provider = RutubeProvider(RutubeCfg(rate_per_sec=1000), YtdlpCfg())
    try:
        respx.get(api).mock(return_value=httpx.Response(204))
        assert await provider.search(TrackQuery(artist="a", title="b")) == []

        respx.get(api).mock(return_value=httpx.Response(200, text="<html>nope</html>"))
        try:
            await provider.search(TrackQuery(artist="a", title="b"))
        except Exception as e:
            assert "JSON" in str(e)
        else:
            raise AssertionError("не-JSON должен быть ошибкой провайдера")
    finally:
        await provider.aclose()


def test_media_url_is_the_rutube_page_not_a_youtube_watch_url():
    """Родитель (YtdlpProvider) подставляет watch-адрес YouTube: для Rutube это был бы чужой экстрактор."""
    provider = RutubeProvider(RutubeCfg(), YtdlpCfg())
    cands = parse_results(payload(), TrackQuery(artist="КИНО", title="Группа крови"), "https://rutube.ru/api", 900)
    assert provider.media_url(cands[0]) == "https://rutube.ru/video/27d9ea7b7eec0ac429b6cc22f8c2268b/"
    bare = cands[0].model_copy(update={"page_url": ""})
    assert provider.media_url(bare) == "https://rutube.ru/video/27d9ea7b7eec0ac429b6cc22f8c2268b/"
