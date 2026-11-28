"""Jamendo (jamendo.com): Creative Commons music, free API key required (a personal `client_id`).

Search `/v3.0/tracks/` returns full-length MP3 links (`audio` for streaming, `audiodownload` for the file), so the
provider needs no page parsing. Without `sources.jamendo.client_id` it is not registered at all.
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx

from app.config import JamendoCfg
from app.net import RateLimiter, make_client, provider_proxy, request_with_backoff
from app.providers.base import Candidate, ProviderError, ProviderUnavailable, StreamSource, TrackQuery
from app.providers.hitmoz import ProgressCb, download_audio

API_URL = "https://api.jamendo.com/v3.0/tracks/"


def parse_tracks(payload: object) -> list[Candidate]:
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        return []
    out: list[Candidate] = []
    for t in results:
        if not isinstance(t, dict) or not t.get("id") or not t.get("name"):
            continue
        audio = t.get("audiodownload") or t.get("audio")
        if not isinstance(audio, str) or not audio.startswith("http"):
            continue
        released = str(t.get("releasedate") or "")
        duration = t.get("duration")
        out.append(Candidate(
            provider="jamendo",
            provider_id=str(t["id"]),
            artist=str(t.get("artist_name") or "").strip(),
            title=str(t.get("name") or "").strip(),
            duration_s=int(duration) if isinstance(duration, int) and duration > 0 else None,
            album=t.get("album_name") or None,
            year=int(released[:4]) if released[:4].isdigit() else None,
            page_url=str(t.get("shareurl") or f"https://www.jamendo.com/track/{t['id']}"),
            download_url=audio,
            cover_url=t.get("image") or t.get("album_image"),
            extra={"license": t.get("license_ccurl") or "", "audio": t.get("audio")},
        ))
    return out


class JamendoProvider:
    """Jamendo catalog: Creative Commons tracks with direct MP3 links."""

    name = "jamendo"

    def __init__(self, cfg: JamendoCfg, client: httpx.AsyncClient | None = None):
        if not cfg.client_id.strip():
            raise ProviderUnavailable("jamendo: не задан sources.jamendo.client_id")
        self.cfg = cfg
        self._own_client = client is None
        self.client = client or make_client(proxy=provider_proxy("jamendo"))
        self.limiter = RateLimiter(cfg.rate_per_sec)
        self._health: dict = {"provider": self.name, "ok": False, "error": None}

    async def search(self, q: TrackQuery, limit: int = 10) -> list[Candidate]:
        query = " ".join(f"{q.artist} {q.title}".split())
        if not query:
            return []
        try:
            resp = await request_with_backoff(
                self.client, "GET", API_URL, limiter=self.limiter, retries=2,
                params={"client_id": self.cfg.client_id, "format": "json", "limit": limit,
                        "search": query, "audioformat": "mp32", "include": "musicinfo"},
            )
            payload = resp.json() if resp.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as e:
            self._health = {"provider": self.name, "ok": False, "error": repr(e)}
            raise ProviderError(f"jamendo: {e!r}") from e
        if not isinstance(payload, dict):
            raise ProviderError("jamendo: пустой ответ")
        if payload.get("headers", {}).get("status") == "failed":
            msg = str(payload.get("headers", {}).get("error_message") or "ошибка API")
            self._health = {"provider": self.name, "ok": False, "error": msg}
            raise ProviderError(f"jamendo: {msg}")
        self._health = {"provider": self.name, "ok": True, "error": None}
        return parse_tracks(payload)[:limit]

    async def enrich(self, c: Candidate) -> Candidate:
        return c.model_copy(update={"enriched": True})

    async def stream(self, c: Candidate) -> StreamSource:
        url = c.download_url or str(c.extra.get("audio") or "")
        if not url:
            raise ProviderError("jamendo: нет ссылки на файл")
        return StreamSource(url=url, client=self.client)

    async def fetch(self, c: Candidate, dest_dir: Path, on_progress: ProgressCb | None = None) -> Path:
        url = c.download_url or str(c.extra.get("audio") or "")
        if not url:
            raise ProviderError("jamendo: нет ссылки на файл")
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{c.artist} - {c.title}")[:80].strip("_") or c.provider_id
        return await download_audio(self.client, url, Path(dest_dir) / f"jamendo_{safe}.mp3",
                                    limiter=self.limiter, on_progress=on_progress, label="jamendo")

    async def health(self, force: bool = False) -> dict:
        return dict(self._health)

    async def aclose(self) -> None:
        if self._own_client:
            await self.client.aclose()
