"""Rutube (rutube.ru): открытый JSON API поиска + файл через yt-dlp.

`GET https://rutube.ru/api/search/video/?query=<текст>&limit=N` отдаёт обычный JSON — без токена, без парсинга
HTML и без смены доменов: это самый живучий источник для российского IP, когда MP3-сайты закрыты или тормозят.
Файлы у Rutube — HLS (видео с дорожкой AAC), поэтому:

* `streams = False`: прослушивание идёт через серверную копию (как у SoundCloud), прямого HTTP-аудио нет;
* скачивание берёт **самый лёгкий** вариант с аудио (`worst[acodec!=none]/bestaudio/best`) и извлекает звук
  ffmpeg-ом (`FFmpegExtractAudio` в `YtdlpProvider.fetch`): на VPS не тянется гигабайт видео ради 4 минут звука.

Отбрасываем клипы длиннее `rutube.max_duration_s`, прямые эфиры и «реакции/разборы» — тем же правилом, что
и у re-upload источников (`is_noise`).
"""

from __future__ import annotations

import logging
import re

import httpx
from pydantic import BaseModel

from app.config import RutubeCfg, YtdlpCfg
from app.net import RateLimiter, make_client, provider_proxy, request_with_backoff
from app.providers.base import Candidate, ProviderError, ProviderUnavailable, TrackQuery
from app.providers.reuploads import is_noise, split_upload_title
from app.providers.ytdlp import YoutubeAccess, YtdlpProvider, search_text

log = logging.getLogger(__name__)

MIN_DURATION_S = 45  # тизеры и «сниппеты» — не трек
# «Виктор Цой- Группа крови» (без пробела перед дефисом) — частая подпись видео на Rutube: приводим к виду,
# который разбирает `split_upload_title` из re-upload источников.
_DASH_FIX = re.compile(r"\s*[–—-]\s*")


class RutubeItem(BaseModel):
    id: str
    title: str = ""
    duration: int | None = None
    video_url: str = ""
    thumbnail_url: str | None = None
    author: dict | None = None
    created_ts: str | None = None
    is_livestream: bool = False
    is_deleted: bool = False
    is_hidden: bool = False


def parse_results(payload: object, q: TrackQuery, base: str, max_duration_s: int) -> list[Candidate]:
    """JSON поиска -> Candidates; мусор, эфиры и слишком длинное отбрасываются."""
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        return []
    query_text = search_text(q)
    out: list[Candidate] = []
    for raw in results:
        if not isinstance(raw, dict):
            continue
        try:
            item = RutubeItem.model_validate(raw)
        except Exception:  # одна кривая строка не должна ломать весь поиск
            continue
        if not item.id or item.is_deleted or item.is_hidden or item.is_livestream:
            continue
        duration = item.duration if isinstance(item.duration, int) and item.duration > 0 else None
        if duration is not None and (duration < MIN_DURATION_S or duration > max_duration_s):
            continue
        title = " ".join((item.title or "").split())
        if not title or is_noise(title, query_text):
            continue
        author = item.author if isinstance(item.author, dict) else {}
        normalized = _DASH_FIX.sub(" - ", title, count=1)
        artist, track = split_upload_title(normalized, q.artist, str(author.get("name") or ""))
        if not track:
            continue
        out.append(Candidate(
            provider="rutube",
            provider_id=item.id,
            artist=artist,
            title=track,
            duration_s=duration,
            page_url=item.video_url or f"{base}/video/{item.id}/",
            cover_url=item.thumbnail_url,
            extra={"original_title": title, "channel": str(author.get("name") or "")},
        ))
    return out


class RutubeProvider(YtdlpProvider):
    """Поиск по API Rutube, файл — yt-dlp (звук извлекается из видео при скачивании)."""

    name = "rutube"
    streams = False
    format_spec = "worst[acodec!=none]/bestaudio/best"  # видео отбрасывается, важен только звук

    def __init__(self, cfg: RutubeCfg, ytdlp_cfg: YtdlpCfg, *, access: YoutubeAccess | None = None) -> None:
        super().__init__(ytdlp_cfg, use_music_search=False, max_parallel=cfg.max_parallel, access=access)
        self.rcfg = cfg
        self.client = make_client(proxy=provider_proxy(self.name), headers={"Accept": "application/json"})
        self.limiter = RateLimiter(cfg.rate_per_sec)

    async def search(self, q: TrackQuery, limit: int = 10) -> list[Candidate]:
        query = " ".join(f"{q.artist} {q.title}".split())
        if not query:
            return []
        try:
            resp = await request_with_backoff(
                self.client,
                "GET",
                f"{self.rcfg.api_url.rstrip('/')}/search/video/",
                limiter=self.limiter,
                params={"query": query, "limit": min(max(limit * 2, 10), 30)},
            )
        except httpx.HTTPError as e:
            raise ProviderError(f"rutube: ошибка сети: {e!r}") from e
        if resp.status_code == 204:  # пустой ответ на редкий запрос
            return []
        if resp.status_code != 200:
            raise ProviderUnavailable(f"rutube: HTTP {resp.status_code} на поиске")
        try:
            payload = resp.json()
        except ValueError as e:
            raise ProviderError("rutube: поиск вернул не JSON") from e
        cands = parse_results(payload, q, self.rcfg.api_url, self.rcfg.max_duration_s)
        return cands[:limit]

    def media_url(self, c: Candidate) -> str:
        # у Rutube страница видео — это и есть ссылка для yt-dlp (родитель подставляет YouTube-адрес)
        return c.page_url or f"https://rutube.ru/video/{c.provider_id}/"

    async def aclose(self) -> None:
        await super().aclose()
        await self.client.aclose()
