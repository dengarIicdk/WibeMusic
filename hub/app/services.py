"""Process-wide singletons: download providers and catalog clients (created in the app lifespan)."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from app.config import get_settings
from app.providers.base import Provider, TrackQuery

if TYPE_CHECKING:
    from app.catalog.deezer import DeezerClient
    from app.catalog.hitmoz_catalog import HitmozCatalog
    from app.catalog.musicbrainz import MusicBrainzClient

log = logging.getLogger(__name__)

# Источник, который только что не ответил, уходит в конец очереди на `DOWN_S` секунд: иначе каждая песня платит
# его таймаут (в РФ так бывает с hitmoz — 5-6 с ожидания перед честным ответом «нет»).
DOWN_S = 600.0


class Services:
    def __init__(self) -> None:
        self.providers: dict[str, Provider] = {}
        self._down: dict[str, float] = {}
        self.deezer: DeezerClient | None = None
        self.hitmoz_catalog: HitmozCatalog | None = None
        self.musicbrainz: MusicBrainzClient | None = None

    def start(self) -> None:
        from app.catalog.deezer import DeezerClient
        from app.catalog.hitmoz_catalog import HitmozCatalog
        from app.catalog.musicbrainz import MusicBrainzClient
        from app.providers.archive import ArchiveProvider
        from app.providers.audius import AudiusProvider
        from app.providers.hitmos_fm import HitmosFmProvider
        from app.providers.hitmoz import HitmozProvider
        from app.providers.reuploads import SoundcloudProvider, YtReuploadProvider
        from app.providers.ytdlp import YoutubeAccess, YtdlpProvider

        settings = get_settings()
        cfg = settings.cfg
        hitmoz = HitmozProvider(cfg.hitmoz)
        youtube = YoutubeAccess(cfg.ytdlp)
        self.providers = {
            "hitmoz": hitmoz,
            "hitmos_fm": HitmosFmProvider(cfg.hitmos_fm),
            "ytdlp": YtdlpProvider(cfg.ytdlp, access=youtube),
            "yt_reupload": YtReuploadProvider(cfg.ytdlp, access=youtube),
            "soundcloud": SoundcloudProvider(cfg.ytdlp),
            # free catalogs: no key needed, they keep search working when the scrapers are down
            "audius": AudiusProvider(cfg.audius),
            "archive": ArchiveProvider(cfg.archive),
        }
        if cfg.jamendo.client_id.strip():
            from app.providers.jamendo import JamendoProvider

            self.providers["jamendo"] = JamendoProvider(cfg.jamendo)
        if settings.soulseek_enabled:
            from app.providers.soulseek import SoulseekProvider

            # not in `sources`: library downloads try it first (`jobs.downloads`), listening never does
            self.providers["soulseek"] = SoulseekProvider(settings.slskd_url, settings.slskd_api_key,
                                                          settings.slskd_download_dir, cfg.soulseek, cfg.matching)
        self.deezer = DeezerClient(cfg.catalog)
        self.hitmoz_catalog = HitmozCatalog(hitmoz)
        self.musicbrainz = MusicBrainzClient(cfg.catalog)

    async def stop(self) -> None:
        for p in self.providers.values():
            try:
                await p.aclose()
            except Exception:
                log.exception("closing provider %s", p.name)
        for c in (self.deezer, self.musicbrainz):
            if c is not None:
                try:
                    await c.aclose()
                except Exception:
                    log.exception("closing catalog client")

    def mark_down(self, name: str, seconds: float = DOWN_S) -> None:
        """Источник не ответил: какое-то время его не спрашиваем первым (совсем не спрашиваем — только если
        он и был последним шансом)."""
        if self._down.get(name, 0.0) < time.monotonic():
            log.info("sources: %s не отвечает, ставим в конец очереди на %d мин", name, seconds // 60)
        self._down[name] = time.monotonic() + seconds

    def mark_ok(self, name: str) -> None:
        self._down.pop(name, None)

    def is_down(self, name: str) -> bool:
        return self._down.get(name, 0.0) > time.monotonic()

    def health(self) -> dict[str, bool]:
        return {n: self.is_down(n) for n in self.providers}

    def provider_order(self, q: TrackQuery, *, for_download: bool = False) -> list[Provider]:
        from app.matching.normalize import is_russian_query

        sources = get_settings().cfg.sources
        names = sources.ru if is_russian_query(q) else sources.default
        if for_download:
            names = [*names, *sources.download_fallback]
        blocked = set(sources.blocked)
        ordered = [n for n in dict.fromkeys(names) if n in self.providers and n not in blocked]
        # сначала здоровые, в своём порядке; те, что недавно не ответили, — в конце (но не выброшены)
        ordered.sort(key=lambda n: self.is_down(n))
        return [self.providers[n] for n in ordered]

    def reupload_providers(self) -> list[Provider]:
        """Sources of re-uploads by small channels: only for copies of explicit tracks without censorship."""
        sources = get_settings().cfg.sources
        blocked = set(sources.blocked)
        return [self.providers[n] for n in sources.reuploads if n in self.providers and n not in blocked]


svc = Services()
