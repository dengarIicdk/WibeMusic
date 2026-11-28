"""Сеть и ускорение: проверка доступности источников и прокси, который переключается из приложения.

В России часть сайтов отвечает секундами или не отвечает вовсе: именно из-за этого песня «долго грузится».
Экран в приложении показывает честные задержки до каждого источника, а прокси (свой VPN/HTTP/SOCKS) применяется
без переустановки — достаточно вставить адрес.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Literal

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app import net
from app.api.schemas import NetProxyIn, NetStatusOut
from app.auth import current_user
from app.config import get_settings
from app.models import User

router = APIRouter(prefix="/api/net", tags=["net"])
log = logging.getLogger(__name__)

# Куда проверяем задержку: то, от чего зависит старт песни и каталог.
PROBES: list[tuple[str, str, str]] = [
    ("deezer", "Каталог Deezer", "https://api.deezer.com/genre"),
    ("hitmoz", "hitmoz", "https://hitmoz.org/"),
    ("yandex", "Яндекс Музыка", "https://api.music.yandex.net/"),
    ("youtube", "YouTube", "https://www.youtube.com/generate_204"),
]
PROBE_TIMEOUT_S = 4.0


async def _probe(client: httpx.AsyncClient, key: str, title: str, url: str) -> dict:
    started = time.perf_counter()
    try:
        r = await client.get(url)
        ok = r.status_code < 500
        error = "" if ok else f"HTTP {r.status_code}"
    except Exception as e:  # таймаут, DNS, TLS — всё это «источник не отвечает»
        ok, error = False, type(e).__name__
    ms = int((time.perf_counter() - started) * 1000)
    return {"id": key, "title": title, "ms": ms, "ok": ok, "error": error}


async def _probe_all() -> list[dict]:
    proxy = net.proxy_url()
    hosts = net.proxy_host_set()
    trust = not (proxy and "*" in hosts)
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_S, follow_redirects=True, trust_env=trust,
                                 proxy=proxy or None) as client:
        return list(await asyncio.gather(*(_probe(client, *p) for p in PROBES)))


def _verdict(items: list[dict]) -> str:
    """Одна фраза для человека: что происходит с сетью."""
    if not any(i["ok"] for i in items):
        return "Источники не отвечают: включите прокси или проверьте интернет"
    slow = [i["title"] for i in items if i["ok"] and i["ms"] > 1200]
    dead = [i["title"] for i in items if not i["ok"]]
    if dead:
        return "Не отвечают: " + ", ".join(dead)
    if slow:
        return "Медленно отвечают: " + ", ".join(slow)
    return "Всё быстро"


@router.get("/status", response_model=NetStatusOut)
async def status(user: User = Depends(current_user)):
    s = get_settings()
    items = await _probe_all()
    from app.services import svc

    for item in items:  # проверка сети — самый честный сигнал здоровья источника
        if not item["ok"]:
            svc.mark_down(item["id"], 300)
        elif item["ms"] < 1200:
            svc.mark_ok(item["id"])
    return NetStatusOut(proxy=net.proxy_url(), hosts=sorted(net.proxy_host_set()), from_app=net.is_overridden(),
                        verdict=_verdict(items), probes=items)


def _valid_proxy(url: str) -> str:
    url = url.strip()
    if not url:
        return ""
    if not url.startswith(("http://", "https://", "socks5://", "socks5h://")):
        raise ValueError("Прокси должен начинаться с http://, https:// или socks5://")
    return url


@router.post("/proxy", response_model=NetStatusOut)
async def set_proxy(body: NetProxyIn, user: User = Depends(current_user)):
    proxy = _valid_proxy(body.proxy)
    hosts = body.hosts.strip()
    s = get_settings()
    cfg = s.cfg
    cfg.net.proxy, cfg.net.proxy_hosts = proxy, hosts
    import yaml

    path = s.config_file
    data: dict = {}
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data.setdefault("net", {})["proxy"] = proxy
    data["net"]["proxy_hosts"] = hosts
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    net.apply_net(proxy, hosts)
    await _reset_clients()
    log.info("net: proxy %s (hosts: %s)", proxy or "direct", hosts or "-")
    items = await _probe_all()
    return NetStatusOut(proxy=proxy, hosts=sorted(net.proxy_host_set()), from_app=True, verdict=_verdict(items),
                        probes=items)


async def _reset_clients() -> None:
    """Клиенты, которые держат соединение (а значит и маршрут), пересоздаются при следующем запросе."""
    from app import listen
    from app.services import svc

    closed: set[int] = set()
    for obj, attrs in ((listen, ("_http", "_media")),):
        for a in attrs:
            c = getattr(obj, a, None)
            if isinstance(c, httpx.AsyncClient):
                setattr(obj, a, None)
                if id(c) not in closed:
                    closed.add(id(c))
                    await _close(c)
    for provider in svc.providers.values():
        own = getattr(provider, "_own_client", True)
        for a in ("_http", "_api"):
            c = getattr(provider, a, None)
            if isinstance(c, httpx.AsyncClient) and id(c) not in closed:
                closed.add(id(c))
                setattr(provider, a, None)
                await _close(c)
        c = getattr(provider, "client", None)
        if own and isinstance(c, httpx.AsyncClient) and id(c) not in closed:
            closed.add(id(c))
            try:
                provider.client = None
                await _close(c)
            except Exception:  # noqa: BLE001 — чужой клиент мог быть общим
                pass


async def _close(c: httpx.AsyncClient) -> None:
    try:
        await c.aclose()
    except Exception as e:  # noqa: BLE001
        log.info("net: client close skipped (%r)", e)


class NetProbeOut(BaseModel):
    """Ответ «Проверить сеть» в приложении."""

    verdict: str
    probes: list[dict] = Field(default_factory=list)


# --- Источники: включить/выключить, приоритет, прокси, сброс «не отвечает» ----------------------------------

SOURCE_TITLES: dict[str, str] = {
    "hitmoz": "hitmoz (MP3)",
    "muzofond": "muzofond (MP3)",
    "hitmos_fm": "hitmos.fm (MP3)",
    "ytdlp": "YouTube Music",
    "yt_reupload": "YouTube-перезаливы",
    "soundcloud": "SoundCloud",
    "rutube": "Rutube",
    "audius": "Audius",
    "archive": "Internet Archive",
    "jamendo": "Jamendo",
    "soulseek": "Soulseek (slskd)",
    "deezer": "Deezer (каталог)",
    "hitmoz_catalog": "hitmoz (каталог)",
    "musicbrainz": "MusicBrainz (каталог)",
}
# Источники звука в этом порядке, если очередь ещё не задана в config.yaml
AUDIO_ORDER = ["hitmoz", "muzofond", "hitmos_fm", "ytdlp", "yt_reupload", "soundcloud", "rutube", "audius",
               "archive", "jamendo"]


class SourceOut(BaseModel):
    name: str
    title: str
    kind: Literal["audio", "catalog"]
    enabled: bool
    proxy: str = ""
    down: bool = False
    down_for_s: float = 0
    timeout_s: float = 0
    in_queue: bool = False
    note: str = ""


class SourcesOut(BaseModel):
    items: list[SourceOut]
    order: list[str]
    persisted: bool = True


class SourceIn(BaseModel):
    name: str
    enabled: bool | None = None
    proxy: str | None = None


class SourcesIn(BaseModel):
    items: list[SourceIn] = Field(default_factory=list)
    order: list[str] | None = None


def _sources_state() -> SourcesOut:
    from app.services import svc

    s = get_settings()
    sources = s.cfg.sources
    queue = [*sources.ru, *sources.default]
    items: list[SourceOut] = []
    for name in sorted(svc.providers):
        if name == "soulseek":
            note = "скачивание в библиотеку (не для прослушивания)"
        elif name in ("yt_reupload", "soundcloud"):
            note = "перезаливы без цензуры"
        else:
            note = ""
        pcfg = svc.provider_cfg(name)
        items.append(SourceOut(
            name=name, title=SOURCE_TITLES.get(name, name), kind="audio", enabled=pcfg.enabled,
            proxy=pcfg.proxy, down=svc.is_down(name), down_for_s=svc.down_for_s(name),
            timeout_s=pcfg.search_timeout_s, in_queue=name in queue, note=note,
        ))
    if svc.deezer is not None:
        items.append(SourceOut(name="deezer", title=SOURCE_TITLES["deezer"], kind="catalog", enabled=True,
                               note="каталог метаданных, всегда включён"))
    if svc.hitmoz_catalog is not None:
        items.append(SourceOut(name="hitmoz_catalog", title=SOURCE_TITLES["hitmoz_catalog"], kind="catalog",
                               enabled=True, note="кириллический поиск, когда Deezer пуст"))
    items.append(SourceOut(name="musicbrainz", title=SOURCE_TITLES["musicbrainz"], kind="catalog",
                           enabled=bool(s.cfg.catalog.musicbrainz),
                           note="второй каталог: треки находятся, когда Deezer пуст"))
    order = [n for n in dict.fromkeys(queue) if n in svc.providers]
    order += [n for n in AUDIO_ORDER if n in svc.providers and n not in order]
    return SourcesOut(items=items, order=order)


@router.get("/sources", response_model=SourcesOut)
async def sources_status(user: User = Depends(current_user)):
    """Что подключено: очередь источников, их бюджеты, прокси и статус «не отвечает»."""
    return _sources_state()


def _persist_sources() -> bool:
    """Записать выбор в config.yaml. False — файл только для чтения (Docker): настройки живут до перезапуска."""
    import yaml

    s = get_settings()
    path = s.config_file
    try:
        data: dict = {}
        if path.is_file():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        data["sources"] = s.cfg.sources.model_dump(mode="json")
        data["providers"] = {k: v.model_dump(mode="json") for k, v in s.cfg.providers.items()}
        data.setdefault("catalog", {})["musicbrainz"] = s.cfg.catalog.musicbrainz
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return True
    except OSError as e:
        log.info("net: config.yaml не записался (%r), настройки источников живут до перезапуска", e)
        return False


@router.post("/sources", response_model=SourcesOut)
async def set_sources(body: SourcesIn, user: User = Depends(current_user)):
    """Включить/выключить источник, задать ему свой прокси и порядок очереди. Применяется сразу."""
    from app.config import ProviderCfg
    from app.services import svc

    s = get_settings()
    cfg = s.cfg
    proxy_changed = False
    for item in body.items:
        name = item.name.strip()
        if item.enabled is not None:
            if name == "musicbrainz":
                cfg.catalog.musicbrainz = bool(item.enabled)
            elif name in ("deezer", "hitmoz_catalog"):
                continue  # каталоги Deezer/hitmoz всегда включены: без них не работают поиск и ссылки
            else:
                pcfg = cfg.providers.setdefault(name, ProviderCfg())
                pcfg.enabled = bool(item.enabled)
        if item.proxy is not None:
            try:
                proxy = _valid_proxy(item.proxy)
            except ValueError:
                continue
            pcfg = cfg.providers.setdefault(name, ProviderCfg())
            if pcfg.proxy != proxy:
                proxy_changed = True
            pcfg.proxy = proxy
    if body.order:
        wanted = [n for n in dict.fromkeys(body.order) if n in svc.providers]
        rest = [n for n in AUDIO_ORDER if n in svc.providers and n not in wanted]
        cfg.sources.ru = [*wanted, *rest]
        cfg.sources.default = [*wanted, *rest]
    persisted = _persist_sources()
    if proxy_changed:
        await _reset_clients()  # новый маршрут — новые соединения
    log.info("net: источники обновлены (%s)", ", ".join(f"{i.name}:{'on' if i.enabled else 'off'}"
                                                       for i in body.items if i.enabled is not None) or "порядок")
    out = _sources_state()
    out.persisted = persisted
    return out


@router.post("/sources/reset", response_model=SourcesOut)
async def reset_sources(user: User = Depends(current_user)):
    """Снять отметки «не отвечает» у всех источников — без перезапуска Hub."""
    from app.services import svc

    svc.clear_down()
    svc.clear_miss()
    log.info("net: статус источников сброшен")
    return _sources_state()
