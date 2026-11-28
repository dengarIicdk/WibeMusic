"""Unified search: library + catalog (Deezer, fallback hitmoz), and raw provider search."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from rapidfuzz import fuzz
from sqlalchemy import delete, or_, select, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app import listen
from app.api.library import track_out
from app.api.schemas import (
    ProviderSearchOut,
    SearchHistoryIn,
    SearchHistoryOut,
    SearchOut,
    SearchTracksOut,
    SemanticOut,
    SuggestItem,
    SuggestOut,
)
from app.auth import current_user
from app.catalog.models import CatalogTrack, SearchResults
from app.config import get_settings
from app.db import get_session
from app.events import bus
from app.library.owned import annotate_albums, annotate_tracks
from app.matching.normalize import has_cyrillic
from app.matching.select import rank_candidates
from app.mixes import embedder
from app.models import CatalogCache, SearchHistory, Track, User, utcnow
from app.providers.base import TrackQuery
from app.services import svc

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/search", tags=["search"])

ROW_LIMIT = 12  # artists and albums: one horizontal row each
TRACK_PAGE = 25  # tracks: the first page, then more as the list is scrolled (GET /api/search/tracks)
HISTORY_LIMIT = 30
SUGGEST_LIMIT = 8  # the dropdown's lines
SUGGEST_ARTISTS = 24  # recently cached Deezer artist searches looked at for names starting with the query
SEMANTIC_TIMEOUT = 1.5  # a search never waits longer for the model than this: it says "нет ответа" instead
SEMANTIC_LIMIT = 20
SEMANTIC_OVERFETCH = 3  # ask the model for more keys than needed: some songs may lag behind the library
SQL_LIMIT = 200  # rows the fast LIKE query may return before ranking
SCAN_LIMIT = 3000  # rows the fuzzy fallback (typos only, when FTS5 matched nothing) may read
TYPO_SCORE = 80  # WRatio from which a candidate of the fallback counts as a match despite a typo


def _recent_queries(user_id: int):
    return select(SearchHistory).where(SearchHistory.user_id == user_id).order_by(
        SearchHistory.searched_at.desc(), SearchHistory.query_key
    ).limit(HISTORY_LIMIT)


@router.get("/history", response_model=SearchHistoryOut)
async def search_history(response: Response, user: User = Depends(current_user),
                         s: AsyncSession = Depends(get_session, scope="function")):
    response.headers["Cache-Control"] = "no-store"
    rows = (await s.execute(_recent_queries(user.id))).scalars()
    return SearchHistoryOut(queries=[row.query for row in rows])


@router.post("/history", response_model=dict[str, bool])
async def remember_search(body: SearchHistoryIn, user: User = Depends(current_user),
                          s: AsyncSession = Depends(get_session, scope="function")):
    # Start with a write: concurrent devices serialize their upsert and pruning in SQLite.
    stmt = insert(SearchHistory).values(
        user_id=user.id, query_key=body.query.casefold(), query=body.query, searched_at=utcnow()
    )
    await s.execute(stmt.on_conflict_do_update(
        index_elements=[SearchHistory.user_id, SearchHistory.query_key],
        set_={"query": stmt.excluded.query, "searched_at": stmt.excluded.searched_at},
    ))
    keep = _recent_queries(user.id).with_only_columns(SearchHistory.query_key)
    await s.execute(delete(SearchHistory).where(
        SearchHistory.user_id == user.id, SearchHistory.query_key.not_in(keep)
    ))
    await s.commit()
    bus.publish(user.id, "search_history", {})
    return {"ok": True}


@router.delete("/history", response_model=dict[str, bool])
async def clear_search_history(user: User = Depends(current_user),
                               s: AsyncSession = Depends(get_session, scope="function")):
    await s.execute(delete(SearchHistory).where(SearchHistory.user_id == user.id))
    await s.commit()
    bus.publish(user.id, "search_history", {})
    return {"ok": True}


@router.get("/suggest", response_model=SuggestOut)
async def suggest(response: Response, q: str = Query(min_length=1), user: User = Depends(current_user),
                  s: AsyncSession = Depends(get_session, scope="function")):
    """The search field's dropdown: what is already known, without a single network request.

    Three sources, in this order: tracks of the library whose title or artist starts with the query (the FTS5 index),
    the user's own past queries, and artist names from Deezer answers that are already in `catalog_cache`. The field
    stays responsive while typing, so this has to cost milliseconds — it is asked for on every keystroke."""
    response.headers["Cache-Control"] = "private, max-age=30"
    q = q.strip()
    items: list[SuggestItem] = []
    seen: set[str] = set()
    nq = q.casefold()

    def add(kind: str, text: str, ref: str | None = None) -> None:
        key = text.casefold()
        if not text or key in seen or len(items) >= SUGGEST_LIMIT:
            return
        seen.add(key)
        items.append(SuggestItem(kind=kind, text=text, ref=ref))  # type: ignore[arg-type]

    match = _fts_match(q)
    if match and len(items) < SUGGEST_LIMIT:
        try:
            rows = (
                await s.execute(
                    text(
                        "SELECT t.title, t.artist FROM tracks_fts f JOIN tracks t ON t.id = f.rowid "
                        "WHERE tracks_fts MATCH :m ORDER BY bm25(tracks_fts) LIMIT :n"
                    ),
                    {"m": match, "n": SUGGEST_LIMIT},
                )
            ).all()
        except OperationalError:  # no FTS5 / not migrated yet: the history and the catalog cache still answer
            rows = []
        for title, _artist in rows:
            add("library", title)

    if len(items) < SUGGEST_LIMIT:
        for row in (await s.execute(_recent_queries(user.id))).scalars():
            if row.query.casefold().startswith(nq):
                add("history", row.query)

    if len(items) < SUGGEST_LIMIT:
        for payload in (
            await s.execute(
                select(CatalogCache.payload_json)
                .where(CatalogCache.key.like("dz:search:artist:%"))
                .order_by(CatalogCache.fetched_at.desc())
                .limit(SUGGEST_ARTISTS)
            )
        ).scalars():
            for artist in (payload or {}).get("v") or []:
                name = artist.get("name") if isinstance(artist, dict) else None
                if name and name.casefold().startswith(nq):
                    add("artist", name, artist.get("ref"))
            if len(items) >= SUGGEST_LIMIT:
                break

    return SuggestOut(items=items)


def _like_score(track: Track, nq: str) -> float:
    """Higher is better: the title itself, then its prefix, then the artist, then anything else that matched."""
    title = track.title.casefold()
    artist = track.artist.casefold()
    if title == nq:
        return 100.0
    if title.startswith(nq):
        return 90.0
    if nq in title:
        return 80.0
    if artist == nq:
        return 70.0
    if nq in artist:
        return 60.0
    return 50.0


def _rank(rows: Iterable[Track], nq: str, limit: int) -> list[Track]:
    scored = sorted(((_like_score(t, nq), t) for t in rows), key=lambda st: (-st[0], st[1].id))
    return [t for _, t in scored[:limit]]


_FTS_WORD_RE = re.compile(r"[\w]+", re.UNICODE)


def _fts_match(q: str) -> str:
    """The FTS5 expression: every word quoted (so `-`, `*`, `OR` and the like of the query are just text), the last
    one a prefix — a half-typed word already finds its tracks."""
    words = _FTS_WORD_RE.findall(q)
    if not words:
        return ""
    return " ".join([*(f'"{w}"' for w in words[:-1]), f'"{words[-1]}"*'])


async def _fts_search(s: AsyncSession, q: str, limit: int) -> list[Track] | None:
    """Tracks by relevance (`bm25`, case folded for every script), most relevant first.

    Returns None when this SQLite has no FTS5 or the index is absent (a DB that has not been migrated): the caller
    then uses the plain queries. An empty list means FTS5 worked and nothing matched."""
    match = _fts_match(q)
    if not match:
        return None
    try:
        ids = (
            await s.execute(
                text("SELECT rowid FROM tracks_fts WHERE tracks_fts MATCH :m ORDER BY bm25(tracks_fts) LIMIT :n"),
                {"m": match, "n": limit},
            )
        ).scalars().all()
    except OperationalError as e:  # no such table/module: keep searching without the index
        log.debug("tracks_fts is unavailable: %r", e)
        return None
    if not ids:
        return []
    rows = (await s.execute(select(Track).where(Track.id.in_(ids)))).scalars().all()
    order = {tid: i for i, tid in enumerate(ids)}
    return sorted(rows, key=lambda t: order.get(t.id, len(order)))


async def _scan_search(s: AsyncSession, q: str, limit: int) -> list[Track]:
    """No FTS5, or it matched nothing: a bounded LIKE (mid-word matches) and one bounded fuzzy pass (typos)."""
    nq = " ".join(q.casefold().split())
    like = f"%{q}%"
    rows = (
        await s.execute(
            select(Track)
            .where(or_(Track.title.ilike(like), Track.artist.ilike(like), Track.album.ilike(like)))
            .limit(SQL_LIMIT)
        )
    ).scalars().all()
    if rows:
        return _rank(rows, nq, limit)
    if not nq:
        return []
    words = nq.split()
    found: list[int] = []
    cols = select(Track.id, Track.artist, Track.title, Track.album).order_by(Track.id).limit(SCAN_LIMIT)
    for tid, artist, title, album in (await s.execute(cols)).all():
        hay = f"{artist} {title} {album or ''}".casefold()
        if all(w in hay for w in words) or fuzz.WRatio(nq, hay) >= TYPO_SCORE:
            found.append(tid)
        if len(found) >= SQL_LIMIT:
            break
    if not found:
        return []
    tracks = (await s.execute(select(Track).where(Track.id.in_(found)))).scalars().all()
    return _rank(tracks, nq, limit)


async def search_library(s: AsyncSession, q: str, limit: int = 20) -> list[Track]:
    """The library's own tracks, most relevant first.

    `tracks_fts` (migration `b3f7a1c92d08`, FTS5) answers in a millisecond and ranks by `bm25`. The scans below are
    only for a SQLite without FTS5, a not-yet-migrated DB, and mid-word/typo queries the tokenizer cannot match."""
    found = await _fts_search(s, q, limit)
    if found:
        return found
    return await _scan_search(s, q, limit)


@router.get("/semantic", response_model=SemanticOut)
async def semantic_search(q: str = Query(min_length=1, max_length=500),
                          limit: int = Query(SEMANTIC_LIMIT, ge=1, le=50),
                          user: User = Depends(current_user),
                          s: AsyncSession = Depends(get_session, scope="function")):
    """Songs of the library closest in meaning to the query (`embedder` `/text`): "грустное и медленное" finds
    «Искала» even though the words are nowhere in the tags.

    Never 5xx: the tab exists only where the Hub reports `semantic_search_v1`, and a model that is down or slow turns
    into `available: false` with a reason the interface shows as is."""
    q = " ".join(q.split())
    if not q:
        return SemanticOut(reason="Пустой запрос")
    if not embedder.configured():
        return SemanticOut(reason="Семантический поиск не настроен: в конфигурации нет embedder")
    try:
        async with embedder.EmbedderClient() as client:
            found = await client.text(q, limit=limit * SEMANTIC_OVERFETCH, prefix="nd:",
                                      timeout_s=get_settings().semantic_timeout_s or SEMANTIC_TIMEOUT)
    except embedder.EmbedderDown as e:
        log.info("semantic search: the embedder is down: %r", e)
        return SemanticOut(reason="Модель не ответила, показать похожие по смыслу нечем")
    keys = [m.key[len("nd:"):] for m in found.results if m.key.startswith("nd:")]
    if not keys:
        return SemanticOut(available=True, reason="Модель не знает ни одной песни вашей библиотеки")
    # one query, not one per key; the model's order is kept
    rows = (await s.execute(select(Track).where(Track.nd_song_id.in_(keys)))).scalars().all()
    by_song = {t.nd_song_id: t for t in rows if t.nd_song_id}
    tracks = [track_out(by_song[k]) for k in keys if k in by_song][:limit]
    if not tracks:
        return SemanticOut(available=True, reason="Похожие песни ещё не проиндексированы")
    return SemanticOut(tracks=tracks, available=True)


async def _no_catalog() -> tuple[SearchResults | None, int | None]:
    """The offline mode's catalog half: nothing, and not a single request to the network."""
    return None, None


@router.get("", response_model=SearchOut)
async def search(q: str = Query(min_length=1), scope: Literal["all", "library"] = "all",
                 user: User = Depends(current_user),
                 s: AsyncSession = Depends(get_session, scope="function")):
    """`scope=library` is the app's offline mode: its own library only."""
    q = q.strip()
    errors: list[str] = []

    async def catalog() -> tuple[SearchResults | None, int | None]:
        """Deezer's artists/albums row and the first page of its tracks, in parallel with the library query."""
        deezer = svc.deezer
        if deezer is None:
            return None, None
        try:
            res, (tracks, nxt) = await asyncio.gather(
                deezer.search(q, kinds=("artist", "album"), limit=ROW_LIMIT),
                deezer.search_track_page(q, 0, TRACK_PAGE),
            )
        except Exception as e:
            log.warning("deezer search failed: %r", e)
            errors.append("Каталог Deezer недоступен")
            return None, None
        res.tracks = tracks
        return res, nxt

    # the library is a local query and the catalog is a network one: neither waits for the other
    library, (res, tracks_next) = await asyncio.gather(
        search_library(s, q), catalog() if scope != "library" else _no_catalog())
    out = SearchOut(library=[track_out(t) for t in library], tracks_next=tracks_next)
    if (scope != "library" and (res is None or not (res.artists or res.tracks))
            and has_cyrillic(q) and svc.hitmoz_catalog is not None):
        try:
            artists = await svc.hitmoz_catalog.search_artists(q)
            res = SearchResults(artists=artists, albums=res.albums if res else [], tracks=res.tracks if res else [])
        except Exception as e:
            log.warning("hitmoz catalog search failed: %r", e)
            errors.append("Каталог hitmoz недоступен")
    if scope != "library" and get_settings().cfg.catalog.musicbrainz and svc.musicbrainz is not None:
        # MusicBrainz — второй каталог метаданных: когда Deezer ничего не нашёл (или не ответил), он добирает
        # треки. Файла у него нет, но `mb:` трек проигрывается и скачивается обычными источниками
        # (`app.listen._resolve_musicbrainz`), поэтому в поиске он полноценный.
        have_tracks = bool(res and res.tracks) or bool(out.library)
        if not have_tracks:
            try:
                found = await asyncio.wait_for(svc.musicbrainz.search_recordings(_mb_artist(q), _mb_title(q),
                                                                                limit=TRACK_PAGE), 4.0)
            except Exception as e:  # каталог не должен ломать поиск
                log.info("musicbrainz search skipped: %r", e)
                found = []
            if found:
                res = res or SearchResults(artists=[], albums=[], tracks=[])
                res.tracks = [*res.tracks, *found]
    if res is not None:
        out.artists = res.artists
        out.albums = await annotate_albums(s, res.albums, user.id)
        out.tracks = await annotate_tracks(s, _unique(res.tracks), user.id)
    out.errors.extend(errors)
    return out


def _mb_artist(q: str) -> str:
    """«Кино - Группа крови» -> «Кино»: у MusicBrainz поля раздельные, а пользователь пишет одной строкой."""
    for sep in (" - ", " – ", " — "):
        if sep in q:
            return q.split(sep, 1)[0].strip()
    return ""


def _mb_title(q: str) -> str:
    for sep in (" - ", " – ", " — "):
        if sep in q:
            return q.split(sep, 1)[1].strip()
    return q.strip()


def _unique(tracks: list[CatalogTrack]) -> list[CatalogTrack]:
    """Deezer may list a track twice; the PWA keys rows by ref."""
    seen: set[str] = set()
    return [t for t in tracks if not (t.ref in seen or seen.add(t.ref))]


@router.get("/tracks", response_model=SearchTracksOut)
async def search_tracks(q: str = Query(min_length=1), offset: int = Query(0, ge=0),
                        limit: int = Query(TRACK_PAGE, ge=1, le=100), user: User = Depends(current_user),
                        s: AsyncSession = Depends(get_session, scope="function")):
    """More catalog tracks for `/api/search` (Deezer only: the hitmoz fallback has no pages)."""
    if svc.deezer is None:
        return SearchTracksOut()
    try:
        tracks, nxt = await svc.deezer.search_track_page(q.strip(), offset, limit)
    except Exception as e:
        log.warning("deezer search page failed: %r", e)
        raise HTTPException(502, "Каталог Deezer недоступен") from e
    return SearchTracksOut(tracks=await annotate_tracks(s, _unique(tracks), user.id), next_offset=nxt)


@router.get("/providers", response_model=ProviderSearchOut)
async def search_providers(q: str = Query(min_length=1), provider: str | None = None,
                           group: Literal["sources", "reuploads"] | None = None,
                           user: User = Depends(current_user)):
    """Raw downloadable files. "Artist - Title" is split for ranking; otherwise results keep provider order.
    `group`: only the regular sources, or only re-uploads by small channels (slower: SoundCloud takes seconds).
    Each file can then be listened to and downloaded by its ref "file:<provider>:<provider_id>" (`app.listen`)."""
    artist, _, title = q.partition(" - ")
    tq = TrackQuery(artist=artist.strip() if title else q.strip(), title=title.strip() if title else "")
    reuploads = {p.name for p in svc.reupload_providers()}
    # Soulseek only when asked by name: a search there takes seconds, its files are for downloads
    names = [provider] if provider else [
        n for n in svc.providers if n != "soulseek" and (group is None or (n in reuploads) == (group == "reuploads"))
    ]
    out = ProviderSearchOut()

    async def one(name: str):
        p = svc.providers.get(name)
        if p is None:
            return []
        try:
            raw = await p.search(TrackQuery(artist=tq.artist, title=tq.title or ""), limit=15)
        except Exception as e:
            out.errors.append(f"{name}: {e}")
            return []
        if title:
            ranked = rank_candidates(tq, raw, get_settings().cfg.matching)
            return ranked or raw
        return raw

    for lst in await asyncio.gather(*(one(n) for n in names)):
        out.candidates.extend(lst)
    await listen.remember_files(out.candidates)
    return out
