"""HomeMusic Hub: FastAPI app (API + PWA static files) with in-process job workers."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.config import get_settings
from app.logging_setup import setup_logging
from app.version import version as version_text

log = logging.getLogger("app")


def _import_handlers() -> None:
    # registering job handlers is a side effect of importing these modules
    import app.imports.core
    import app.jobs.downloads
    import app.mixes.core

    try:
        import app.ai.pipeline  # noqa: F401
    except ImportError:
        log.warning("assistant pipeline not available")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    for d in (s.library_dir, s.staging_dir, s.trash_dir, s.backups_dir):
        d.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(db.run_migrations)
    db.init_engine()

    from app import listen
    from app import net as net_mod
    from app.housekeeping import scheduler_loop
    from app.jobs.downloads import playlist_adds_loop
    from app.jobs.queue import WorkerPool, recover_stale
    from app.mixes import smart, wave
    from app.mixes.core import schedule_loop
    from app.plays import scrobbles_loop
    from app.services import svc

    # Прокси, сохранённый из приложения, важнее .env: он и есть «ускорение» на этом компьютере.
    if s.cfg.net.proxy or s.cfg.net.proxy_hosts:
        net_mod.apply_net(s.cfg.net.proxy, s.cfg.net.proxy_hosts)
        log.info("net: proxy from config %s", s.cfg.net.proxy or "(empty)")
    svc.start()
    # телефон находит компьютер в домашней сети сам: вводить адрес руками не нужно
    from app import discovery
    discovery_transport = (
        await discovery.start(version_text(), s.hub_port) if s.cfg.net.discovery else None
    )
    _import_handlers()
    pool = WorkerPool(s.cfg.jobs.workers)
    tasks: list[asyncio.Task] = []
    if not s.disable_background:
        n = await recover_stale()
        if n:
            log.info("re-queued %s interrupted jobs", n)
        pool.start()
        tasks.append(asyncio.create_task(scheduler_loop(), name="scheduler"))
        tasks.append(asyncio.create_task(scrobbles_loop(), name="scrobbles"))
        tasks.append(asyncio.create_task(schedule_loop(), name="mixes"))
        tasks.append(asyncio.create_task(playlist_adds_loop(), name="playlist-adds"))
    log.info("hub started")
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
        if discovery_transport is not None:
            discovery_transport.close()
        await pool.stop()
        await listen.reset()
        await wave.reset()
        await smart.reset()
        await svc.stop()
        await db.dispose()


def create_app() -> FastAPI:
    from app.api import (
        admin,
        admin_system,
        auth,
        catalog,
        downloads,
        events,
        imports,
        insights,
        library,
        listen,
        medialib,
        mixes,
        playlists,
        plays,
        search,
        smart_shuffle,
        stats,
        system,
        uploads,
        wave,
    )
    from app.api import (
        net as net_api,
    )

    app = FastAPI(title="HomeMusic Hub", version="0.1.0", lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None)
    for r in (auth.router, search.router, catalog.router, downloads.router, listen.router, library.router, medialib.router,
              uploads.router, playlists.router, plays.router, mixes.router, wave.router, smart_shuffle.router, imports.router, events.router, system.router, admin.router,
              insights.router, net_api.router, stats.router, admin_system.router):
        app.include_router(r)
    try:
        from app.api import assistant

        app.include_router(assistant.router)
    except ImportError:
        pass

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Внутренняя ошибка сервера"}, status_code=500)

    static = get_settings().static_dir
    if (static / "index.html").is_file():
        if (static / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "Не найдено"}, status_code=404)
            f = (static / path).resolve()
            if path and f.is_file() and static.resolve() in f.parents:
                headers = {"Cache-Control": "no-cache"} if f.name in ("sw.js", "manifest.webmanifest") else None
                return FileResponse(f, headers=headers)
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
