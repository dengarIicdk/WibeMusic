"""Internet Archive (archive.org): public-domain and Creative Commons audio, no key needed.

The advanced search returns items; an item's `/metadata/{identifier}` lists its files, and the best audio file is
served from `/download/{identifier}/{name}`. One search is cheap, so the file list is resolved lazily — when the
candidate is streamed, downloaded or enriched — and cached per item.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from app.config import ArchiveCfg
from app.net import RateLimiter, make_client, provider_proxy, request_with_backoff
from app.providers.base import Candidate, ProviderError, StreamSource, TrackQuery
from app.providers.hitmoz import ProgressCb, download_audio, parse_duration

SEARCH_URL = "https://archive.org/advancedsearch.php"
META_URL = "https://archive.org/metadata/"
DOWNLOAD_URL = "https://archive.org/download/"

# best first: VBR/lossy MP3 above anything else, since the Hub only serves what browsers play
_FORMAT_RANK = {"vbr mp3": 0, "mp3": 1, "128kbps mp3": 2, "64kbps mp3": 3, "m4a": 4, "ogg vorbis": 5, "flac": 6}
_AUDIO_EXT = (".mp3", ".m4a", ".ogg", ".oga", ".opus")

_TIME_RE = re.compile(r"^(\d+(?::\d+)?(?::\d+)?)(?:\.\d+)?$")


def parse_length(value: object) -> int | None:
    """Archive durations come as `'245.67'` (seconds) or `'4:05'`; both become whole seconds."""
    text = str(value or "").strip()
    if not text:
        return None
    if ":" in text:
        return parse_duration(text)
    m = _TIME_RE.match(text)
    if not m:
        return None
    try:
        return int(float(m.group(1)))
    except ValueError:
        return None


def parse_search(payload: object) -> list[Candidate]:
    """`advancedsearch.php` payload -> Candidates, one per item (the file is picked later)."""
    if not isinstance(payload, dict):
        return []
    docs = (payload.get("response") or {}).get("docs")
    if not isinstance(docs, list):
        return []
    out: list[Candidate] = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        ident = doc.get("identifier")
        title = doc.get("title")
        if not isinstance(ident, str) or not ident or not isinstance(title, str):
            continue
        creator = doc.get("creator")
        if isinstance(creator, list):
            artist = ", ".join(str(x) for x in creator if x)
        else:
            artist = str(creator or "").strip()
        date = str(doc.get("date") or "")[:4]
        out.append(Candidate(
            provider="archive",
            provider_id=ident,
            artist=artist,
            title=" ".join(title.split()),
            year=int(date) if date.isdigit() else None,
            # the item page and the thumbnail service both accept the identifier as is; quote it for the URL
            page_url=f"https://archive.org/details/{quote(ident)}",
            cover_url=f"https://archive.org/services/img/{quote(ident)}",
            extra={"identifier": ident, "downloads": doc.get("downloads")},
        ))
    return out


def pick_file(files: list[dict]) -> dict | None:
    """Best playable audio file of an item (MP3 first, then the codecs the light copy can handle)."""
    best: tuple[int, int, dict] | None = None
    for f in files:
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or "")
        if not name.lower().endswith(_AUDIO_EXT):
            continue
        fmt = str(f.get("format") or "").strip().lower()
        rank = _FORMAT_RANK.get(fmt)
        if rank is None:
            rank = 9 if name.lower().endswith(".mp3") else 20
        size = f.get("size")
        try:
            size_i = int(size) if size is not None else 0
        except (TypeError, ValueError):
            size_i = 0
        key = (rank, -size_i, f)
        if best is None or key[:2] < best[:2]:
            best = key
    return best[2] if best else None


class ArchiveProvider:
    """Search the Internet Archive and stream/download the audio file of a found item."""

    name = "archive"

    def __init__(self, cfg: ArchiveCfg, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self._own_client = client is None
        self.client = client or make_client(proxy=provider_proxy("archive"))
        self.limiter = RateLimiter(cfg.rate_per_sec)
        self._meta: dict[str, tuple[float, dict | None]] = {}
        self._health: dict = {"provider": self.name, "ok": False, "error": None}

    async def _meta_for(self, identifier: str) -> dict | None:
        hit = self._meta.get(identifier)
        if hit and time.monotonic() - hit[0] < 3600:
            return hit[1]
        try:
            resp = await request_with_backoff(self.client, "GET", META_URL + quote(identifier),
                                             limiter=self.limiter, retries=2)
            data = resp.json() if resp.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as e:
            self._health = {"provider": self.name, "ok": False, "error": repr(e)}
            raise ProviderError(f"archive: {e!r}") from e
        if not isinstance(data, dict):
            self._meta[identifier] = (time.monotonic(), None)
            return None
        self._meta[identifier] = (time.monotonic(), data)
        self._health = {"provider": self.name, "ok": True, "error": None}
        if len(self._meta) > 200:  # keep the cache small: entries are only useful for minutes
            for k in list(self._meta)[:100]:
                self._meta.pop(k, None)
        return data

    async def _file_for(self, c: Candidate) -> tuple[dict, dict]:
        """(metadata payload, chosen file) — raises ProviderError when the item has no playable audio."""
        data = await self._meta_for(c.provider_id)
        if not data:
            raise ProviderError(f"archive: запись {c.provider_id} недоступна")
        files = data.get("files") if isinstance(data.get("files"), list) else []
        chosen = pick_file(files)
        if chosen is None:
            raise ProviderError(f"archive: в записи {c.provider_id} нет аудиофайла")
        return data, chosen

    def _url(self, identifier: str, name: str) -> str:
        return DOWNLOAD_URL + quote(identifier) + "/" + quote(name, safe="/")

    async def search(self, q: TrackQuery, limit: int = 10) -> list[Candidate]:
        artist, title = q.artist.strip(), q.title.strip()
        if not artist and not title:
            return []
        # Archive search is loose: rank_candidates filters what comes back, so ask narrowly (metadata only)
        wanted = " ".join(f"{artist} {title}".split())
        query = f'mediatype:(audio) AND (title:("{wanted}")'
        if artist:
            query += f' OR (title:("{title}") AND creator:("{artist}"))'
        query += ")"
        try:
            resp = await request_with_backoff(
                self.client, "GET", SEARCH_URL, limiter=self.limiter, retries=2,
                params=[("q", query), ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "creator"),
                        ("fl[]", "date"), ("fl[]", "downloads"), ("rows", min(self.cfg.max_items, limit * 2)),
                        ("page", 1), ("output", "json")],
            )
            payload = resp.json() if resp.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as e:
            self._health = {"provider": self.name, "ok": False, "error": repr(e)}
            raise ProviderError(f"archive: {e!r}") from e
        if not isinstance(payload, dict):
            raise ProviderError("archive: пустой ответ поиска")
        self._health = {"provider": self.name, "ok": True, "error": None}
        return parse_search(payload)[:limit]

    async def enrich(self, c: Candidate) -> Candidate:
        """Fill duration and the real artist from the item's metadata; a broken item keeps the search data."""
        try:
            data, chosen = await self._file_for(c)
        except ProviderError:
            return c.model_copy(update={"enriched": True})
        meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        creator = meta.get("artist") or meta.get("creator") or c.artist
        if isinstance(creator, list):
            creator = ", ".join(str(x) for x in creator if x)
        name = str(chosen.get("name") or "")
        return c.model_copy(update={
            "artist": str(creator or c.artist).strip(),
            "duration_s": parse_length(chosen.get("length")) or c.duration_s,
            "download_url": self._url(c.provider_id, name),
            "extra": {**c.extra, "file": name, "format": chosen.get("format")},
            "enriched": True,
        })

    async def stream(self, c: Candidate) -> StreamSource:
        if c.download_url:
            return StreamSource(url=c.download_url, client=self.client)
        _, chosen = await self._file_for(c)
        return StreamSource(url=self._url(c.provider_id, str(chosen.get("name") or "")), client=self.client)

    async def fetch(self, c: Candidate, dest_dir: Path, on_progress: ProgressCb | None = None) -> Path:
        url = c.download_url
        ext = ".mp3"
        if not url:
            _, chosen = await self._file_for(c)
            name = str(chosen.get("name") or "")
            ext = Path(name).suffix.lower() or ".mp3"
            url = self._url(c.provider_id, name)
        else:
            ext = Path(str(c.extra.get("file") or "")).suffix.lower() or ".mp3"
        safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", c.provider_id)[:80]
        return await download_audio(self.client, url, Path(dest_dir) / f"archive_{safe_id}{ext}",
                                    limiter=self.limiter, on_progress=on_progress, label="archive")

    async def health(self, force: bool = False) -> dict:
        return dict(self._health)

    async def aclose(self) -> None:
        if self._own_client:
            await self.client.aclose()
