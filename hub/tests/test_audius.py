"""Audius provider: discovery, search parsing and stream URL, all from saved payload shapes."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.config import AudiusCfg
from app.providers.audius import AudiusProvider, parse_tracks
from app.providers.base import ProviderUnavailable, TrackQuery

DISCOVERY = {"data": ["https://discoveryprovider.audius.co", "https://discovery2.audius.co"]}
SEARCH = {"data": [
    {
        "id": "D7KyD",
        "title": "Группа крови",
        "duration": 287,
        "permalink": "/kino/gruppa-krovi",
        "is_streamable": True,
        "genre": "Rock",
        "artwork": {"150x150": "https://img/150.jpg", "480x480": "https://img/480.jpg"},
        "user": {"name": "Кино", "handle": "kino"},
    },
    {"id": "gone", "title": "Deleted", "is_streamable": False, "user": {"name": "x"}},
]}


def test_parse_tracks():
    cands = parse_tracks(SEARCH)
    assert len(cands) == 1
    c = cands[0]
    assert (c.provider, c.provider_id) == ("audius", "D7KyD")
    assert (c.artist, c.title, c.duration_s) == ("Кино", "Группа крови", 287)
    assert c.page_url == "https://audius.co/kino/gruppa-krovi"
    assert c.cover_url == "https://img/480.jpg"


def test_parse_tracks_junk():
    assert parse_tracks(None) == []
    assert parse_tracks({"data": "nope"}) == []
    assert parse_tracks({"data": [{"title": "no id"}]}) == []


async def test_search_and_stream():
    cfg = AudiusCfg()
    c = httpx.AsyncClient()
    p = AudiusProvider(cfg, client=c)
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.get("https://api.audius.co/").respond(json=DISCOVERY)
            search = mock.get("https://discoveryprovider.audius.co/v1/tracks/search").respond(json=SEARCH)
            found = await p.search(TrackQuery(artist="Кино", title="Группа крови"), limit=5)
            assert [x.provider_id for x in found] == ["D7KyD"]
            sent = search.calls[0].request.url
            assert sent.params["query"] == "Кино Группа крови"
            assert sent.params["limit"] == "5"
            assert sent.params["app_name"] == "WibeMusic"

            src = await p.stream(found[0])
            assert src.url == "https://discoveryprovider.audius.co/v1/tracks/D7KyD/stream?app_name=WibeMusic"
            assert src.client is c
    finally:
        await c.aclose()


async def test_discovery_failure():
    c = httpx.AsyncClient()
    p = AudiusProvider(AudiusCfg(), client=c)
    try:
        with respx.mock as mock:
            mock.get("https://api.audius.co/").respond(status_code=503)
            with pytest.raises(ProviderUnavailable):
                await p.search(TrackQuery(artist="Кино", title="Группа крови"))
    finally:
        await c.aclose()


async def test_enrich_keeps_candidate_on_error():
    c = httpx.AsyncClient()
    p = AudiusProvider(AudiusCfg(), client=c)
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.get("https://api.audius.co/").respond(json=DISCOVERY)
            mock.get(url__regex=r"https://discoveryprovider\.audius\.co/v1/tracks/D7KyD.*").respond(status_code=500)
            cand = parse_tracks(SEARCH)[0].model_copy(update={"duration_s": None})
            out = await p.enrich(cand)
            assert out.duration_s is None and out.enriched is True
    finally:
        await c.aclose()
