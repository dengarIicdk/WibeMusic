"""«Моя волна» (MIXES.md 7): see app/mixes/wave.py."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import PlayEventsOut, WaveNextIn, WaveOut, WaveScriptsOut, WaveStartIn, WaveTrackOut
from app.auth import current_user
from app.db import get_session
from app.library.owned import annotate_tracks
from app.mixes import wave
from app.models import Track, User

router = APIRouter(prefix="/api/wave", tags=["wave"])

_scripts_cache: tuple[float, dict[str, int]] | None = None
SCRIPTS_TTL_S = 120.0


@router.get("/scripts", response_model=WaveScriptsOut)
async def scripts(s: AsyncSession = Depends(get_session, scope="function")):
    """Сколько песен библиотеки в каждом алфавите: режимы «Кириллица»/«Латиница»/«Японский» показывают это числом,
    чтобы было видно, что за ними стоит, а не «непонятно как подобранная» музыка."""
    global _scripts_cache
    now = time.monotonic()
    if _scripts_cache and now - _scripts_cache[0] < SCRIPTS_TTL_S:
        counts, total = _scripts_cache[1], sum(_scripts_cache[1].values())
        return WaveScriptsOut(counts=counts, total=total)
    from app.matching.normalize import script_of

    rows = (await s.execute(select(Track.title, Track.artist).where(Track.nd_song_id.is_not(None)))).all()
    counts: dict[str, int] = {"latin": 0, "ru": 0, "ja": 0, "": 0}
    for title, artist in rows:
        key = script_of(title, artist) or ""
        counts[key] = counts.get(key, 0) + 1
    _scripts_cache = (now, counts)
    return WaveScriptsOut(counts=counts, total=len(rows))


async def track_outs(s: AsyncSession, cands: list, user_id: int) -> list[WaveTrackOut]:
    """The candidates as the API's tracks: the catalog record with the library state, the generator, the sound."""
    annotated = await annotate_tracks(s, [c.track for c in cands if c.track.source not in ("nd", "file")], user_id)
    by_ref = {t.ref: t for t in annotated}
    tracks: list[WaveTrackOut] = []
    for c in cands:
        base = by_ref.get(c.track.ref)
        d = base.model_dump() if base is not None else c.track.model_dump()
        if c.nd_song_id:
            d.update(owned=True, nd_song_id=c.nd_song_id, library_track_id=c.library_track_id or d.get("library_track_id"))
        g = wave.top_generator(c)
        tracks.append(WaveTrackOut(**d, generator=g, generator_title=wave.generator_title(g), familiar=c.familiar,
                                   sim=c.sim))
    return tracks


async def wave_out(s: AsyncSession, b: wave.Batch, user_id: int) -> WaveOut:
    tracks = await track_outs(s, b.tracks, user_id)
    recorded = None
    if b.recorded is not None:
        r = b.recorded
        recorded = PlayEventsOut(accepted=r.accepted, duplicates=r.duplicates, rejected=r.rejected)
    return WaveOut(session_id=b.session_id, title=b.title, mode=b.mode,  # type: ignore[arg-type]
                   seed=b.seed, tracks=tracks, pending=b.pending, recorded=recorded)


@router.post("/start", response_model=WaveOut)
async def start(body: WaveStartIn | None = None, user: User = Depends(current_user),
                s: AsyncSession = Depends(get_session, scope="function")):
    """A new wave: the user's own, or from a track / an artist. The first 5 tracks (the seed first)."""
    body = body or WaveStartIn()
    request = body.model_dump(mode="json", exclude_none=True)
    if not body.only_library:  # the analytics' body stays what it was before the flag existed
        request.pop("only_library", None)
    try:
        b = await wave.start(user, body.seed.model_dump(exclude_none=True) if body.seed else None, body.mode,
                             lang=body.lang, origin=body.origin, client=body.client, restart_of=body.restart_of,
                             request=request, only_library=body.only_library)
    except wave.WaveError as e:
        raise HTTPException(e.status, str(e)) from e
    return await wave_out(s, b, user.id)


@router.post("/{session_id}/next", response_model=WaveOut)
async def next_(session_id: str, body: WaveNextIn, user: User = Depends(current_user),
                s: AsyncSession = Depends(get_session, scope="function")):
    """The events since the last call; the next 5 tracks, picked again with them (they replace `queued`)."""
    try:
        b = await wave.next_batch(user, session_id, body.played, body.queued)
    except wave.WaveError as e:
        raise HTTPException(e.status, str(e)) from e
    return await wave_out(s, b, user.id)
