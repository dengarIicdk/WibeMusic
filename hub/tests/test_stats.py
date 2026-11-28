"""«Итоги» (app/api/stats.py): свои события — свои цифры, без аналитики извне."""

from __future__ import annotations

from datetime import timedelta

import pytest
import respx
from sqlalchemy import select

from app.models import PlayEvent, User, utcnow
from tests.support import app_client
from tests.test_mixes import ND


@pytest.fixture
async def env(hub_env, monkeypatch: pytest.MonkeyPatch):
    from app.db import session_scope
    from app.main import create_app

    nd = ND()
    app = create_app()
    async with app.router.lifespan_context(app):
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="navidrome.test").mock(side_effect=nd.handler)
            async with app_client(app) as client:
                async with session_scope() as s:
                    admin_id = (await s.execute(select(User.id).where(User.nd_username == "admin"))).scalar_one()
                yield {"client": client, "admin": admin_id}


async def test_stats_are_built_from_the_users_own_events(env) -> None:
    c = env["client"]
    admin_id: int = env["admin"]
    from app.db import session_scope

    async with session_scope() as s:
        now = utcnow()
        s.add_all([
            PlayEvent(user_id=admin_id, event_id="st-1", ts=now - timedelta(days=1), kind="start",
                      client="pwa", context="wave:abc", track_metadata={"title": "Песня", "artist_credit": "Артист"},
                      playback_id="p1", listened_ms=120_000),
            PlayEvent(user_id=admin_id, event_id="pr-1", ts=now - timedelta(days=1), kind="progress",
                      client="pwa", context="wave:abc", track_metadata={"title": "Песня", "artist_credit": "Артист"},
                      playback_id="p1", listened_ms=200_000),
            PlayEvent(user_id=admin_id, event_id="fi-1", ts=now - timedelta(days=1), kind="finish",
                      client="pwa", context="wave:abc", track_metadata={"title": "Песня", "artist_credit": "Артист"},
                      playback_id="p1"),
            PlayEvent(user_id=admin_id, event_id="st-2", ts=now - timedelta(days=2), kind="start",
                      client="pwa", context="search", track_metadata={"title": "Другая", "artist_credit": "Второй"},
                      playback_id="p2", listened_ms=60_000),
            PlayEvent(user_id=admin_id, event_id="sk-2", ts=now - timedelta(days=2), kind="skip",
                      client="pwa", context="search", track_metadata={"title": "Другая", "artist_credit": "Второй"},
                      playback_id="p2", position_s=5, duration_s=200),
        ])
        await s.commit()

    r = await c.get("/api/stats/summary", params={"days": 7})

    assert r.status_code == 200, r.text
    d = r.json()
    assert d["started"] == 2 and d["skipped"] == 1 and d["finished"] == 1
    assert d["active_days"] == 2
    # чекпойнты одного воспроизведения не суммируются: берётся максимум (200 с + 60 с)
    assert d["minutes"] == 4, d["minutes"]
    assert d["on_repeat"]["title"] == "Песня"
    assert [x["title"] for x in d["top_artists"]][0] == "Артист"
    contexts = {x["title"]: x["plays"] for x in d["contexts"]}
    assert contexts == {"Волна": 1, "Поиск": 1}


async def test_stats_are_only_the_callers(env) -> None:
    """Чужие события в «Итоги» не попадают: запрос фильтруется по пользователю."""
    c = env["client"]
    from app.db import session_scope

    async with session_scope() as s:
        other = (await s.execute(select(User).where(User.nd_username == "other"))).scalar_one_or_none()
        if other is None:
            other = User(nd_username="other", nd_password_enc="x")
            s.add(other)
            await s.flush()
        s.add(PlayEvent(user_id=other.id, event_id="o-1", ts=utcnow() - timedelta(days=1), kind="start",
                        client="pwa", context="wave:x", track_metadata={"title": "Чужая", "artist_credit": "Чужой"}))
        await s.commit()

    d = (await c.get("/api/stats/summary", params={"days": 7})).json()

    assert all(x["title"] != "Чужой" for x in d["top_artists"])
    assert "Чужая" not in [x["title"] for x in d["top_tracks"]]


@pytest.mark.parametrize("days", [0, 400])
async def test_the_period_is_bounded(env, days: int) -> None:
    assert (await env["client"].get("/api/stats/summary", params={"days": days})).status_code == 422
