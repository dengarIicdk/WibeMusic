"""Сеть и ускорение: проверка доступности источников и прокси, который переключается из приложения.

В России часть сайтов отвечает секундами или не отвечает вовсе: именно из-за этого песня «долго грузится».
Экран в приложении показывает честные задержки до каждого источника, а прокси (свой VPN/HTTP/SOCKS) применяется
без переустановки — достаточно вставить адрес.
"""

from __future__ import annotations

import asyncio
import time

import logging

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
    for p in svc.providers.values():
        own = getattr(p, "_own_client", True)
        for a in ("_http", "_api"):
            c = getattr(p, a, None)
            if isinstance(c, httpx.AsyncClient) and id(c) not in closed:
                closed.add(id(c))
                setattr(p, a, None)
                await _close(c)
        c = getattr(p, "client", None)
        if own and isinstance(c, httpx.AsyncClient) and id(c) not in closed:
            closed.add(id(c))
            try:
                p.client = None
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
