"""Jamendo provider: the API needs a client_id, tracks carry direct MP3 links."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.config import JamendoCfg
from app.providers.base import ProviderError, ProviderUnavailable, TrackQuery
from app.providers.jamendo import JamendoProvider, parse_tracks

TRACKS = {"headers": {"status": "success", "code": 0}, "results": [
    {
        "id": "12345",
        "name": "Sunrise",
        "artist_name": "Some Artist",
        "album_name": "Free Album",
        "duration": 214,
        "releasedate": "2021-04-02",
        "audio": "https://prod-1.storage.jamendo.com/?trackid=12345&format=mp31",
        "audiodownload": "https://prod-1.storage.jamendo.com/?trackid=12345&format=mp32",
        "image": "https://usercontent.jamendo.com/cover.jpg",
        "shareurl": "https://www.jamendo.com/track/12345/sunrise",
        "license_ccurl": "https://creativecommons.org/licenses/by/4.0/",
    },
    {"id": "999", "name": "No audio"},
]}


def test_parse_tracks():
    cands = parse_tracks(TRACKS)
    assert len(cands) == 1
    c = cands[0]
    assert (c.provider, c.provider_id) == ("jamendo", "12345")
    assert (c.artist, c.title, c.duration_s, c.year) == ("Some Artist", "Sunrise", 214, 2021)
    assert c.download_url.endswith("format=mp32")
    assert c.page_url == "https://www.jamendo.com/track/12345/sunrise"


def test_needs_client_id():
    with pytest.raises(ProviderUnavailable):
        JamendoProvider(JamendoCfg())


async def test_search_and_stream():
    c = httpx.AsyncClient()
    p = JamendoProvider(JamendoCfg(client_id="test-key"), client=c)
    try:
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get("https://api.jamendo.com/v3.0/tracks/").respond(json=TRACKS)
            found = await p.search(TrackQuery(artist="Some Artist", title="Sunrise"), limit=3)
            assert [x.provider_id for x in found] == ["12345"]
            params = route.calls[0].request.url.params
            assert params["client_id"] == "test-key" and params["search"] == "Some Artist Sunrise"
            assert params["audioformat"] == "mp32"

            src = await p.stream(found[0])
            assert src.url.endswith("format=mp32")
    finally:
        await c.aclose()


async def test_api_error_message():
    c = httpx.AsyncClient()
    p = JamendoProvider(JamendoCfg(client_id="bad"), client=c)
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.get("https://api.jamendo.com/v3.0/tracks/").respond(
                json={"headers": {"status": "failed", "error_message": "invalid client_id"}})
            with pytest.raises(ProviderError) as e:
                await p.search(TrackQuery(artist="A", title="B"))
            assert "invalid client_id" in str(e.value)
    finally:
        await c.aclose()
