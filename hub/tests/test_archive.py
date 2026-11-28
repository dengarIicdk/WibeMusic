"""Internet Archive provider: search parsing, file picking, lazy metadata and the download URL."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.config import ArchiveCfg
from app.providers.archive import ArchiveProvider, parse_length, parse_search, pick_file
from app.providers.base import ProviderError, TrackQuery

SEARCH = {"response": {"numFound": 2, "docs": [
    {"identifier": "gta-sa-ost", "title": "Kino - Gruppa Krovi", "creator": ["Kino"], "date": "1988-01-01"},
    {"title": "no identifier", "creator": "x"},
]}}
META = {"metadata": {"identifier": "gta-sa-ost", "creator": "Kino"}, "files": [
    {"name": "Kino - Gruppa Krovi.flac", "format": "Flac", "size": "30000000"},
    {"name": "Kino - Gruppa Krovi.mp3", "format": "VBR MP3", "length": "287.42", "size": "7000000"},
    {"name": "cover.jpg", "format": "JPEG"},
]}


def test_parse_length():
    assert parse_length("287.42") == 287
    assert parse_length("4:47") == 287
    assert parse_length("1:00:00") == 3600
    assert parse_length("") is None
    assert parse_length("n/a") is None


def test_pick_file_prefers_mp3():
    f = pick_file(META["files"])
    assert f and f["name"] == "Kino - Gruppa Krovi.mp3"
    assert pick_file([{"name": "cover.jpg", "format": "JPEG"}]) is None


def test_parse_search():
    cands = parse_search(SEARCH)
    assert len(cands) == 1
    c = cands[0]
    assert c.provider_id == "gta-sa-ost" and c.artist == "Kino"
    assert c.year == 1988
    assert c.page_url == "https://archive.org/details/gta-sa-ost"


async def test_search_enrich_and_stream():
    c = httpx.AsyncClient()
    p = ArchiveProvider(ArchiveCfg(), client=c)
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.get("https://archive.org/advancedsearch.php").respond(json=SEARCH)
            mock.get("https://archive.org/metadata/gta-sa-ost").respond(json=META)
            found = await p.search(TrackQuery(artist="Кино", title="Группа крови"), limit=5)
            assert [x.provider_id for x in found] == ["gta-sa-ost"]

            out = await p.enrich(found[0])
            assert out.duration_s == 287
            assert out.download_url == "https://archive.org/download/gta-sa-ost/Kino%20-%20Gruppa%20Krovi.mp3"

            src = await p.stream(out)
            assert src.url == out.download_url

            src2 = await p.stream(found[0])  # unresolved candidate: the file is picked lazily
            assert src2.url == out.download_url
    finally:
        await c.aclose()


async def test_item_without_audio(tmp_path):
    c = httpx.AsyncClient()
    p = ArchiveProvider(ArchiveCfg(), client=c)
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.get("https://archive.org/advancedsearch.php").respond(json=SEARCH)
            mock.get("https://archive.org/metadata/gta-sa-ost").respond(
                json={"metadata": {"identifier": "gta-sa-ost"}, "files": [{"name": "book.pdf"}]})
            found = await p.search(TrackQuery(artist="Кино", title="Группа крови"))
            with pytest.raises(ProviderError):
                await p.fetch(found[0], tmp_path)
    finally:
        await c.aclose()
