"""Audius (audius.co): free independent music over a public API, no account or key.

Discovery: `GET https://api.audius.co` returns `{"data": ["https://discoveryprovider…", …]}`; every other call goes
to one of those hosts. Search finds whole tracks (no previews), and `/v1/tracks/{id}/stream` redirects to the file,
which is what listening and downloading use.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import httpx

from app.config import AudiusCfg
from app.net import RateLimiter, make_client, provider_proxy, request_with_backoff
from app.providers.base import Candidate, ProviderError, ProviderUnavailable, StreamSource, TrackQuery
from app.providers.hitmoz import ProgressCb, download_audio

log = logging.getLogger(__name__)

DISCOVERY_TTL_S = 3600.0


def parse_tracks(payload: object) -> list[Candidate]:
    """`/v1/tracks/search` payload -> Candidates; unstreamable and deleted tracks are dropped."""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    out: list[Candidate] = []
    for t in data:
        if not isinstance(t, dict) or not isinstance(t.get("id"), str):
            continue
        if t.get("is_streamable") is False or t.get("is_delete") is True:
            continue
        user = t.get("user") if isinstance(t.get("user"), dict) else {}
        artwork = t.get("artwork") if isinstance(t.get("artwork"), dict) else {}
        duration = t.get("duration")
        permalink = str(t.get("permalink") or "")
        out.append(Candidate(
            provider="audius",
            provider_id=t["id"],
            artist=str(user.get("name") or user.get("handle") or "").strip(),
            title=str(t.get("title") or "").strip(),
            duration_s=int(duration) if isinstance(duration, int) and duration > 0 else None,
            page_url=f"https://audius.co{permalink}" if permalink.startswith("/") else permalink,
            cover_url=artwork.get("480x480") or artwork.get("150x150"),
            extra={"genre": t.get("genre") or "", "handle": user.get("handle") or ""},
        ))
    return out


class AudiusProvider:
    """Search and stream free tracks from the Audius network."""

    name = "audius"

    def __init__(self, cfg: AudiusCfg, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self._own_client = client is None
        self.client = client or make_client(proxy=provider_proxy("audius"))
        self.limiter = RateLimiter(cfg.rate_per_sec)
        self._host: str | None = None
        self._checked_at = 0.0
        self._lock = asyncio.Lock()
        self._health: dict = {"provider": self.name, "host": None, "ok": False, "error": None}

    async def host(self, force: bool = False) -> str:
        async with self._lock:
            if self._host and not force and time.monotonic() - self._checked_at < DISCOVERY_TTL_S:
                return self._host
            try:
                resp = await request_with_backoff(self.client, "GET", self.cfg.api_url.rstrip("/") + "/",
                                                  limiter=self.limiter, retries=2)
                nodes = (resp.json() or {}).get("data") if resp.status_code == 200 else None
            except (httpx.HTTPError, ValueError) as e:
                self._health = {"provider": self.name, "host": None, "ok": False, "error": repr(e)}
                raise ProviderUnavailable(f"audius: discovery не отвечает: {e!r}") from e
            host = next((n for n in nodes or [] if isinstance(n, str) and n.startswith("http")), None)
            if host is None:
                self._health = {"provider": self.name, "host": None, "ok": False, "error": "no discovery node"}
                raise ProviderUnavailable("audius: нет доступных узлов")
            self._host = host.rstrip("/")
            self._checked_at = time.monotonic()
            self._health = {"provider": self.name, "host": self._host, "ok": True, "error": None}
            return self._host

    async def _get(self, path: str, params: dict | None = None) -> dict:
        host = await self.host()
        try:
            resp = await request_with_backoff(self.client, "GET", host + path, limiter=self.limiter, retries=2,
                                              params=params)
        except httpx.HTTPError as e:
            self._host = None
            raise ProviderError(f"audius: ошибка сети: {e!r}") from e
        if resp.status_code != 200:
            if resp.status_code in (404, 400):
                return {}
            self._host = None
            raise ProviderError(f"audius: HTTP {resp.status_code}")
        try:
            return resp.json() or {}
        except ValueError as e:
            raise ProviderError("audius: ответ не JSON") from e

    async def search(self, q: TrackQuery, limit: int = 10) -> list[Candidate]:
        query = " ".join(f"{q.artist} {q.title}".split())
        if not query:
            return []
        payload = await self._get("/v1/tracks/search", {"query": query, "limit": limit, "app_name": self.cfg.app_name})
        return parse_tracks(payload)[:limit]

    async def enrich(self, c: Candidate) -> Candidate:
        """The track endpoint fills in a missing duration/cover; a failure is not fatal."""
        try:
            payload = await self._get(f"/v1/tracks/{c.provider_id}", {"app_name": self.cfg.app_name})
        except ProviderError:
            return c.model_copy(update={"enriched": True})
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return c.model_copy(update={"enriched": True})
        duration = data.get("duration")
        artwork = data.get("artwork") if isinstance(data.get("artwork"), dict) else {}
        return c.model_copy(update={
            "duration_s": int(duration) if isinstance(duration, int) and duration > 0 else c.duration_s,
            "cover_url": artwork.get("480x480") or c.cover_url,
            "enriched": True,
        })

    async def stream(self, c: Candidate) -> StreamSource:
        host = await self.host()
        url = f"{host}/v1/tracks/{c.provider_id}/stream?app_name={self.cfg.app_name}"
        return StreamSource(url=url, client=self.client)

    async def fetch(self, c: Candidate, dest_dir: Path, on_progress: ProgressCb | None = None) -> Path:
        host = await self.host()
        url = f"{host}/v1/tracks/{c.provider_id}/stream?app_name={self.cfg.app_name}"
        return await download_audio(self.client, url, Path(dest_dir) / f"audius_{c.provider_id}.mp3",
                                    limiter=self.limiter, on_progress=on_progress, label="audius")

    async def health(self, force: bool = False) -> dict:
        try:
            await self.host(force=force)
        except ProviderUnavailable:
            pass
        return dict(self._health)

    async def aclose(self) -> None:
        if self._own_client:
            await self.client.aclose()
