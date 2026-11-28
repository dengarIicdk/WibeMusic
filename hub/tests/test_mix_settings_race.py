"""Первое открытие пустого аккаунта: несколько экранов сразу просят настройки микса.

Живой баг чистой установки: `GET /api/taste/onboarding` дважды параллельно → `INSERT INTO mix_settings` дважды →
`UNIQUE constraint failed: mix_settings.user_id` → 500 на первой же странице. Гонка воспроизводится
детерминированно: два соединения оба видят «строки нет», первое вставляет и коммитит, второе пытается вставить.
"""

from __future__ import annotations

import pytest
import respx

from tests.support import app_client
from tests.test_mixes import ND


@pytest.fixture
async def env(hub_env, monkeypatch: pytest.MonkeyPatch):
    from app.db import session_scope
    from app.main import create_app
    from app.models import User

    nd = ND()
    app = create_app()
    async with app.router.lifespan_context(app):
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="navidrome.test").mock(side_effect=nd.handler)
            async with app_client(app) as client:
                async with session_scope() as s:
                    uid = (await s.execute(__import__("sqlalchemy").select(User.id))).scalars().first()
                yield {"client": client, "user_id": uid}


async def test_a_lost_insert_race_returns_the_winners_row(env) -> None:
    from app.db import session_scope
    from app.mixes import core

    uid = env["user_id"]
    async with session_scope() as first:
        # оба соединения прочитали «нет строки» до любых вставок
        async with session_scope() as second:
            assert await first.get(core.MixSettings, uid) is None
            assert await second.get(core.MixSettings, uid) is None

            mine = await core.settings_of(first, uid)
            await first.commit()
            assert mine.user_id == uid

            # второй проигрывает гонку вставки: вместо 500 он получает строку победителя
            theirs = await core.settings_of(second, uid)
            await second.commit()

    assert theirs.user_id == uid
    async with session_scope() as s:
        rows = (await s.execute(__import__("sqlalchemy").select(core.MixSettings))).scalars().all()
    assert len([r for r in rows if r.user_id == uid]) == 1, "строка настроек должна быть одна"
