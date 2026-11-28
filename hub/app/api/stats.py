"""«Итоги»: что человек слушал за период — из своих же событий, без внешней аналитики.

Считается по `play_events` (start/skip/finish/like): треки, исполнители, альбомы, откуда запускали, сколько
минут. Экрану это нужно, чтобы показать «ваш месяц» так, как это делают стриминги, но на локальных данных.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import StatsOut, StatsRow
from app.auth import current_user
from app.db import get_session
from app.models import PlayEvent, User, utcnow

router = APIRouter(prefix="/api/stats", tags=["stats"])
log = logging.getLogger(__name__)

# kind → как это называть человеку
CONTEXT_NAMES = {"wave": "Волна", "mix": "Микс дня", "album": "Альбомы", "playlist": "Плейлисты", "search": "Поиск",
                 "artist": "Исполнители", "library": "Библиотека", "liked": "Понравившиеся"}


def _meta(key: str):
    """Deezer/Navidrome metadata of the event's track (JSON in `track_metadata`)."""
    return func.json_extract(PlayEvent.track_metadata, f"$.{key}")


@router.get("/summary", response_model=StatsOut)
async def summary(
    days: int = Query(30, ge=1, le=366),
    user: User = Depends(current_user),
    s: AsyncSession = Depends(get_session, scope="function"),
):
    since: datetime = utcnow() - timedelta(days=days)
    where = (PlayEvent.user_id == user.id, PlayEvent.ts >= since, PlayEvent.target_type == "track")

    async def count_of(kind: str) -> int:
        return int((await s.execute(select(func.count()).select_from(PlayEvent).where(*where, PlayEvent.kind == kind))
                    ).scalar_one() or 0)

    started, finished, skipped, liked = (await _gather(count_of(k) for k in ("start", "finish", "skip", "like")))
    active_days = int((await s.execute(select(func.count(func.distinct(func.date(PlayEvent.ts))))
                                       .where(*where))).scalar_one() or 0)
    # прослушанные минуты: чекпойнты `progress` одного воспроизведения накопительные, поэтому берём максимум на
    # `playback_id`, а не сумму всех строк
    per_playback = (select(func.max(PlayEvent.listened_ms).label("ms"))
                    .where(*where, PlayEvent.listened_ms.is_not(None))
                    .group_by(PlayEvent.playback_id).subquery())
    listened = int((await s.execute(select(func.coalesce(func.sum(per_playback.c.ms), 0)))).scalar_one() or 0)

    rows = (await s.execute(
        select(_meta("artist_credit").label("artist"), _meta("title").label("title"), func.count().label("n"))
        .where(*where, PlayEvent.kind.in_(("start", "finish")))
        .group_by("artist", "title").order_by(func.count().desc()).limit(200)
    )).all()
    by_artist: dict[str, StatsRow] = {}
    for artist, title, n in rows:
        if not artist:
            continue
        row = by_artist.setdefault(artist, StatsRow(title=artist, plays=0))
        row.plays += int(n)
    top_artists = sorted(by_artist.values(), key=lambda r: -r.plays)[:10]
    top_tracks = [StatsRow(title=title or "—", subtitle=artist, plays=int(n)) for artist, title, n in rows[:10]]

    albums = (await s.execute(
        select(_meta("album").label("album"), _meta("artist_credit").label("artist"), func.count().label("n"))
        .where(*where, PlayEvent.kind.in_(("start", "finish")))
        .group_by("album", "artist").order_by(func.count().desc()).limit(8)
    )).all()
    top_albums = [StatsRow(title=album or "—", subtitle=artist, plays=int(n)) for album, artist, n in albums if album]

    ctx_rows = (await s.execute(
        select(PlayEvent.context, func.count().label("n")).where(*where, PlayEvent.kind == "start")
        .group_by(PlayEvent.context).order_by(func.count().desc()).limit(30)
    )).all()
    merged: dict[str, int] = {}
    for context, n in ctx_rows:
        key = (context or "").split(":")[0] or "other"
        merged[CONTEXT_NAMES.get(key, "Другое")] = merged.get(CONTEXT_NAMES.get(key, "Другое"), 0) + int(n)

    return StatsOut(
        days=days,
        started=started,
        finished=finished,
        skipped=skipped,
        liked=liked,
        active_days=active_days,
        minutes=int(listened // 60000) if listened else _minutes_from_durations(started),
        skip_rate=round(skipped / max(1, started), 3),
        top_artists=top_artists,
        top_tracks=top_tracks,
        top_albums=top_albums,
        on_repeat=top_tracks[0] if top_tracks else None,
        contexts=[StatsRow(title=k, plays=v) for k, v in sorted(merged.items(), key=lambda x: -x[1])[:6]],
    )


def _minutes_from_durations(started: int) -> int:
    """Грубая оценка, если чекпойнтов нет: три с половиной минуты на запуск."""
    return int(started * 3.5)


async def _gather(coros: Any) -> list[int]:
    import asyncio

    return list(await asyncio.gather(*coros))

