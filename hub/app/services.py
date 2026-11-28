"""Process-wide singletons: download providers and catalog clients (created in the app lifespan)."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from app.config import ProviderCfg, get_settings
from app.providers.base import Provider, TrackQuery

if TYPE_CHECKING:
    from app.catalog.deezer import DeezerClient
    from app.catalog.hitmoz_catalog import HitmozCatalog
    from app.catalog.musicbrainz import MusicBrainzClient

log = logging.getLogger(__name__)

# Источник, который только что не ответил, уходит в конец очереди на `DEFAULT_DOWN_S` секунд: иначе каждая песня
# платит его таймаут (в РФ так бывает с hitmoz — 5-6 с ожидания перед честным ответом «нет»).
# Отдельный источник может задать своё время в config.yaml: `providers.hitmoz.down_s`.
DOWN_S = 600.0


class Services:
    def __init__(self) -> None:
        self.providers: dict[str, Provider] = {}
        self._down: dict[str, float] = {}
        # (provider, artist, title) -> когда искать снова: «нет» запоминается, чтобы повторное нажатие не платило
        # те же секунды второй раз (`providers.*.miss_cache_s`)
        self._miss: dict[tuple[str, str, str], float] = {}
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
        from app.providers.muzofond import MuzofondProvider
        from app.providers.reuploads import SoundcloudProvider, YtReuploadProvider
        from app.providers.rutube import RutubeProvider
        from app.providers.ytdlp import YoutubeAccess, YtdlpProvider

        settings = get_settings()
        cfg = settings.cfg
        hitmoz = HitmozProvider(cfg.hitmoz)
        youtube = YoutubeAccess(cfg.ytdlp)
        self.providers = {
            "hitmoz": hitmoz,
            "hitmos_fm": HitmosFmProvider(cfg.hitmos_fm),
            "muzofond": MuzofondProvider(cfg.muzofond),
            "ytdlp": YtdlpProvider(cfg.ytdlp, access=youtube),
            "yt_reupload": YtReuploadProvider(cfg.ytdlp, access=youtube),
            "soundcloud": SoundcloudProvider(cfg.ytdlp),
            # Rutube: открытый JSON API, работает с российского IP, когда MP3-сайты блокируют
            "rutube": RutubeProvider(cfg.rutube, cfg.ytdlp, access=youtube),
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

    def mark_down(self, name: str, seconds: float | None = None) -> None:
        """Источник не ответил: какое-то время его не спрашиваем первым (совсем не спрашиваем — только если
        он и был последним шансом)."""
        seconds = DOWN_S if seconds is None else seconds
        if self._down.get(name, 0.0) < time.monotonic():
            log.info("sources: %s не отвечает, ставим в конец очереди на %d мин", name, seconds // 60)
        self._down[name] = time.monotonic() + seconds

    def provider_cfg(self, name: str) -> ProviderCfg:
        """Бюджет источника из config.yaml (`providers.<name>`), иначе значения по умолчанию."""
        return get_settings().cfg.providers.get(name) or ProviderCfg()

    def mark_miss(self, name: str, q: TrackQuery) -> None:
        """«Этого трека у источника нет» на `miss_cache_s` секунд: повторный запрос не ждёт его снова."""
        ttl = self.provider_cfg(name).miss_cache_s
        if ttl > 0:
            self._miss[(name, q.artist.lower(), q.title.lower())] = time.monotonic() + ttl

    def is_miss(self, name: str, q: TrackQuery) -> bool:
        key = (name, q.artist.lower(), q.title.lower())
        until = self._miss.get(key)
        if until is None:
            return False
        if until > time.monotonic():
            return True
        self._miss.pop(key, None)
        return False

    def clear_miss(self, name: str | None = None) -> None:
        """Сброс негативного кэша (кнопка «искать заново» / смена источника)."""
        if name is None:
            self._miss.clear()
        else:
            for key in [k for k in self._miss if k[0] == name]:
                self._miss.pop(key, None)

    def mark_ok(self, name: str) -> None:
        self._down.pop(name, None)

    def clear_down(self, name: str | None = None) -> None:
        """Снять отметку «не отвечает» (кнопка в настройках) — без перезапуска Hub."""
        if name is None:
            self._down.clear()
        else:
            self._down.pop(name, None)

    def down_for_s(self, name: str) -> float:
        """Сколько ещё секунд источник останется в конце очереди (0 — он здоров)."""
        return max(0.0, round(self._down.get(name, 0.0) - time.monotonic(), 1))

    def is_down(self, name: str) -> bool:
        return self._down.get(name, 0.0) > time.monotonic()

    def health(self) -> dict[str, bool]:
        return {n: self.is_down(n) for n in self.providers}

    def budget(self) -> float:
        """Сколько секунд поиск по одному треку ждёт источники суммарно (`sources.search_budget_s`)."""
        return get_settings().cfg.sources.search_budget_s

    def provider_order(self, q: TrackQuery, *, for_download: bool = False) -> list[Provider]:
        from app.matching.normalize import is_russian_query

        sources = get_settings().cfg.sources
        names = sources.ru if is_russian_query(q) else sources.default
        if for_download:
            names = [*names, *sources.download_fallback]
        blocked = set(sources.blocked)
        ordered = [n for n in dict.fromkeys(names)
                   if n in self.providers and n not in blocked and self.provider_cfg(n).enabled]
        # сначала здоровые, в своём порядке; те, что недавно не ответили, — в конце (но не выброшены)
        ordered.sort(key=lambda n: self.is_down(n))
        return [self.providers[n] for n in ordered]

    def reupload_providers(self) -> list[Provider]:
        """Sources of re-uploads by small channels: only for copies of explicit tracks without censorship."""
        sources = get_settings().cfg.sources
        blocked = set(sources.blocked)
        return [self.providers[n] for n in sources.reuploads if n in self.providers and n not in blocked]


svc = Services()
