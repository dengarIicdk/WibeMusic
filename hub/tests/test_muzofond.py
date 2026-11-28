"""muzofond provider: parsing of a real saved page + provider with respx mocks (mirrors, 404, empty)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from app.config import MuzofondCfg
from app.providers.base import ProviderError, ProviderUnavailable, TrackQuery
from app.providers.muzofond import (
    MuzofondProvider,
    decode_direct,
    is_empty_search,
    parse_search,
)

FIX = Path(__file__).parent / "fixtures" / "muzofond"
BASE = "https://muzofond.fm"
CDN = ("https://dl3s4.muzofond.fm/aHR0cDovL2YubXAzcG9pc2submV0L21wMy8wMDMvMDQxLzczNC8zMDQxNzM0Lm1wMw==")
MP3 = b"ID3\x04\x00" + b"\x00" * (150 * 1024)


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_decode_direct():
    assert decode_direct(CDN) == "http://f.mp3poisk.net/mp3/003/041/734/3041734.mp3"
    assert decode_direct("https://dl3s4.muzofond.fm/") is None
    assert decode_direct(None) is None
    assert decode_direct("https://example.test/file.mp3") is None  # already a plain file URL


def test_parse_search():
    res = parse_search(fx("search.html"), BASE)
    # only the main result list: the «Популярное» sidebar on the page is ignored
    assert len(res) == 3
    c = res[0]
    assert (c.provider, c.provider_id, c.artist, c.title, c.duration_s) == (
        "muzofond", "3041734", "КИНО", "Группа крови", 284)
    assert c.page_url == f"{BASE}/track/7777495"
    assert c.download_url == CDN
    assert c.cover_url == f"{BASE}/img/albums/373841_small.jpg"
    assert c.extra["direct_url"] == "http://f.mp3poisk.net/mp3/003/041/734/3041734.mp3"
    assert all(x.download_url and x.download_url.startswith("https://dl3s4.muzofond.fm/") for x in res)


def test_empty_search():
    assert is_empty_search(fx("empty.html"))
    assert parse_search(fx("empty.html"), BASE) == []


@pytest.fixture
async def provider():
    client = httpx.AsyncClient(follow_redirects=True)
    p = MuzofondProvider(MuzofondCfg(rate_per_sec=1000), client=client)
    p.base_delay = 0.01
    yield p
    await client.aclose()


@respx.mock
async def test_search_and_fetch(provider, tmp_path):
    respx.get(f"{BASE}/").mock(return_value=httpx.Response(200, text="<html></html>"))
    search = respx.get(f"{BASE}/search/КИНО%20Группа%20крови").mock(
        return_value=httpx.Response(200, text=fx("search.html")))
    respx.get(CDN).mock(return_value=httpx.Response(200, content=MP3, headers={"Content-Type": "audio/mpeg"}))
    res = await provider.search(TrackQuery(artist="КИНО", title="Группа крови"), limit=3)
    assert len(res) == 3 and search.called
    c = await provider.enrich(res[0])
    assert c.enriched and not res[0].enriched
    path = await provider.fetch(c, tmp_path)
    assert path.name == "muzofond_3041734.mp3" and path.read_bytes()[:3] == b"ID3"
    stream = await provider.stream(c)
    assert stream.url == CDN and stream.media_type == "audio/mpeg"


@respx.mock
async def test_mirror_is_used_when_the_first_domain_is_blocked(provider):
    cfg = MuzofondCfg(domains=["blocked.test", "muzofond.org"], rate_per_sec=1000)
    client = httpx.AsyncClient(follow_redirects=True)
    p = MuzofondProvider(cfg, client=client)
    p.base_delay = 0.01
    try:
        respx.get("https://blocked.test/").mock(return_value=httpx.Response(403))
        respx.get("https://muzofond.org/").mock(return_value=httpx.Response(200, text="<html></html>"))
        respx.get("https://muzofond.org/search/КИНО%20Группа%20крови").mock(
            return_value=httpx.Response(200, text=fx("search.html")))
        res = await p.search(TrackQuery(artist="КИНО", title="Группа крови"))
        assert res and len(res) == 3
        # the search went through the second mirror: its rows are parsed, the blocked domain is remembered as dead
        assert respx.calls.call_count >= 3
        health = await p.health()
        assert health["ok"] is True and health["domain"] == "muzofond.org"
    finally:
        await client.aclose()


@respx.mock
async def test_404_means_nothing_found_not_failure(provider):
    respx.get(f"{BASE}/").mock(return_value=httpx.Response(200, text="<html></html>"))
    respx.get(f"{BASE}/search/a%20b").mock(return_value=httpx.Response(404))
    assert await provider.search(TrackQuery(artist="a", title="b")) == []


@respx.mock
async def test_unavailable(provider):
    respx.get(f"{BASE}/").mock(side_effect=httpx.ConnectError("down"))
    respx.get("https://muzofond.org/").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(ProviderUnavailable):
        await provider.search(TrackQuery(artist="a", title="b"))
    assert (await provider.health())["ok"] is False


@respx.mock
async def test_fetch_rejects_non_audio(provider, tmp_path):
    respx.get(CDN).mock(return_value=httpx.Response(200, text="<html>nope</html>"))
    c = parse_search(fx("search.html"), BASE)[0]
    with pytest.raises(ProviderError):
        await provider.fetch(c, tmp_path)
    assert list(tmp_path.iterdir()) == []
