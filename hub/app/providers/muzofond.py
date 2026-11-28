"""muzofond (muzofond.fm, muzofond.org): MP3 aggregator, server-rendered search, no token.

Track rows live in `ul.songsListen > li.item[data-id]`:

    <li class="item" data-id="3041734" data-duration="284" data-img="/img/albums/373841_small.jpg">
      <li class="play" data-id="3041734" data-url="https://dl3s4.muzofond.fm/aHR0…"></li>
      <span class="artist">КИНО</span><a data-trackLink href="/track/5028021"><span class="track">Группа крови</span></a>
      <div class="duration"> 04:44 </div>

`data-url` is the site CDN with the audio behind it: the base64 tail decodes to the direct MP3
(`http://f.mp3poisk.net/mp3/003/041/734/3041734.mp3`, ~320 kbps), and the CDN link itself answers with
`audio/mpeg` and Range support — downloading and listening use it as is, so no signed URL is needed.

Domains are tried in order and re-checked every `HEALTH_TTL_S`: a blocked mirror (403/404/DNS) is skipped instead of
costing a timeout on every track.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from app.config import MuzofondCfg
from app.net import RateLimiter, make_client, provider_proxy, request_with_backoff
from app.providers.base import Candidate, ProviderError, ProviderUnavailable, StreamSource, TrackQuery
from app.providers.hitmoz import HEALTH_TTL_S, ProgressCb, abs_url, download_audio, parse_duration

log = logging.getLogger(__name__)

MAX_PARALLEL_DOWNLOADS = 2
DOMAIN_DOWN_S = 1800  # зеркало, которое молчит, не пробуем полчаса
_TRACK_LINK = "a[data-trackLink]"


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def decode_direct(url: str | None) -> str | None:
    """`https://dl3s4.muzofond.fm/aHR0cDovL2YubXAzcG9pc2s…` -> `http://f.mp3poisk.net/mp3/xxx/xxx/xxx/xxx.mp3`.

    The tail is base64 (sometimes without padding) of the file URL on the partner CDN. Kept as `extra.direct_url`:
    a provider page may hand out a redirecting link, the decoded one is the file itself."""
    if not url:
        return None
    token = url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    if not token or "." in token:
        return None
    try:
        text = base64.b64decode(token + "=" * (-len(token) % 4), validate=False).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    return text if text.startswith(("http://", "https://")) else None


def parse_search(html: str, base_url: str) -> list[Candidate]:
    """Search/collection page -> Candidates. The first `ul.songsListen` is the result list itself (other lists on the
    page are «popular» sidebars: they are ignored so a query does not return what the site has elsewhere)."""
    tree = HTMLParser(html)
    rows = tree.css("ul.songsListen > li.item[data-id]") or tree.css("li.item[data-id]")
    out: list[Candidate] = []
    seen: set[str] = set()
    for row in rows:
        attrs = row.attributes
        pid = (attrs.get("data-id") or "").strip()
        if not pid or pid in seen:
            continue
        seen.add(pid)
        play = row.css_first("li.play[data-url]")
        download_url = play.attributes.get("data-url") if play is not None else None
        artist_n = row.css_first(".trackTitle span.artist")
        title_n = row.css_first(".trackTitle span.track") or row.css_first(".trackTitle a")
        link = row.css_first(_TRACK_LINK)
        duration = attrs.get("data-duration")
        dur_node = row.css_first(".duration")
        image = attrs.get("data-img")
        out.append(Candidate(
            provider="muzofond",
            provider_id=pid,
            artist=" ".join(artist_n.text().split()) if artist_n is not None else "",
            title=" ".join(title_n.text().split()) if title_n is not None else "",
            duration_s=(int(duration) if duration and duration.isdigit()
                        else parse_duration(dur_node.text() if dur_node is not None else None)),
            page_url=abs_url(link.attributes.get("href") if link is not None else None, base_url) or "",
            download_url=download_url,
            cover_url=abs_url(image, base_url),
            extra={"direct_url": decode_direct(download_url)},
        ))
    return out


def is_empty_search(html: str) -> bool:
    return not HTMLParser(html).css("ul.songsListen > li.item[data-id]") and not HTMLParser(html).css(
        "li.item[data-id]")


class MuzofondProvider:
    """muzofond: search with direct MP3 links through the site CDN (~320 kbps, no token)."""

    name = "muzofond"

    def __init__(self, cfg: MuzofondCfg, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self._own_client = client is None
        self.client = client or make_client(headers={"Accept-Language": cfg.accept_language},
                                            proxy=provider_proxy("muzofond"))
        self.limiter = RateLimiter(cfg.rate_per_sec)
        self.download_sem = asyncio.Semaphore(max(1, cfg.max_parallel_downloads))
        self.retries = 2
        self.base_delay = 1.5
        self.health_ttl_s = HEALTH_TTL_S
        self._base_url: str | None = None
        self._checked_at = 0.0
        self._health: dict = {"provider": self.name, "domain": None, "ok": False, "latency_ms": None}
        self._base_lock = asyncio.Lock()
        self._domain_down: dict[str, float] = {}  # зеркало -> до какого времени его не пробуем

    async def _check_domains(self) -> str:
        errors: list[str] = []
        # Зеркало, которое только что не ответило, не пробуется `DOMAIN_DOWN_S` секунд: иначе каждый проход
        # по списку платит его таймаут, хотя живое зеркало ответило бы сразу.
        now = time.monotonic()
        self._domain_down = {d: t for d, t in getattr(self, "_domain_down", {}).items() if t > now}
        alive = [d for d in self.cfg.domains if self._domain_down.get(d, 0.0) <= now] or list(self.cfg.domains)
        for domain in alive:
            url = domain if "://" in domain else f"https://{domain}/"
            t0 = time.monotonic()
            try:
                resp = await request_with_backoff(self.client, "GET", url, limiter=self.limiter, retries=0)
            except httpx.HTTPError as e:
                self._domain_down[domain] = time.monotonic() + DOMAIN_DOWN_S
                errors.append(f"{domain}: {e!r}")
                continue
            if resp.status_code != 200:
                self._domain_down[domain] = time.monotonic() + DOMAIN_DOWN_S
                errors.append(f"{domain}: HTTP {resp.status_code}")
                continue
            base = _origin(str(resp.url))
            self._health = {
                "provider": self.name,
                "domain": urlsplit(base).netloc,
                "base_url": base,
                "configured": domain,
                "ok": True,
                "latency_ms": round((time.monotonic() - t0) * 1000, 1),
                "checked_at": datetime.now(UTC).isoformat(),
                "error": None,
            }
            return base
        self._health = {
            "provider": self.name,
            "domain": None,
            "base_url": None,
            "ok": False,
            "latency_ms": None,
            "checked_at": datetime.now(UTC).isoformat(),
            "error": "; ".join(errors) or "no domains configured",
        }
        raise ProviderUnavailable(f"muzofond: ни одно зеркало не отвечает ({'; '.join(errors)})")

    async def base_url(self, force: bool = False) -> str:
        async with self._base_lock:
            if self._base_url and not force and time.monotonic() - self._checked_at < self.health_ttl_s:
                return self._base_url
            self._base_url = None
            self._checked_at = time.monotonic()
            self._base_url = await self._check_domains()
            return self._base_url

    def invalidate(self) -> None:
        self._base_url = None
        self._checked_at = 0.0

    async def health(self, force: bool = False) -> dict:
        try:
            await self.base_url(force=force)
        except ProviderUnavailable:
            pass
        return dict(self._health)

    async def search(self, q: TrackQuery, limit: int = 10) -> list[Candidate]:
        query = " ".join(f"{q.artist} {q.title}".split())
        if not query:
            return []
        base = await self.base_url()
        path = f"/search/{quote(query)}"
        try:
            resp = await request_with_backoff(self.client, "GET", base + path, limiter=self.limiter,
                                              retries=self.retries, base_delay=self.base_delay)
        except httpx.HTTPError as e:
            self.invalidate()
            raise ProviderError(f"muzofond: ошибка сети: {e!r}") from e
        if resp.status_code == 404:  # the site answers 404 for a query it has nothing for
            return []
        if resp.status_code != 200:
            self.invalidate()
            raise ProviderError(f"muzofond: HTTP {resp.status_code} на {path}")
        cands = parse_search(resp.text, _origin(str(resp.url)))
        if not cands:
            log.info("muzofond: нет результатов для %r", query)
        return cands[:limit]

    async def enrich(self, c: Candidate) -> Candidate:
        """The search row already has the title, duration and the file link: returns a copy marked enriched."""
        return c.model_copy(update={"enriched": True})

    async def fetch(self, c: Candidate, dest_dir: Path, on_progress: ProgressCb | None = None) -> Path:
        if not c.download_url:
            raise ProviderError("muzofond: нет ссылки на MP3")
        dest = Path(dest_dir) / f"muzofond_{c.provider_id}.mp3"
        async with self.download_sem:
            return await download_audio(
                self.client,
                c.download_url,
                dest,
                limiter=self.limiter,
                on_progress=on_progress,
                retries=self.retries,
                base_delay=self.base_delay,
                label="muzofond",
            )

    async def stream(self, c: Candidate) -> StreamSource:
        if not c.download_url:
            raise ProviderError("muzofond: нет ссылки на MP3")
        return StreamSource(url=c.download_url, client=self.client)

    async def aclose(self) -> None:
        if self._own_client:
            await self.client.aclose()
