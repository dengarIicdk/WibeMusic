"""Source resilience: per-provider budget, «down» marking and the negative cache of empty answers.

The point of these checks: one site that hangs (a timeout) or answers 403/503 must not cost the whole search — the
next source is asked at once, and the dead one is not asked first again for a while.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from app.jobs.downloads import looks_unavailable, search_provider
from app.providers.base import Candidate, ProviderError, TrackQuery
from app.services import svc
from tests.support import FakeProvider

Q = TrackQuery(artist="Кино", title="Группа крови")


def cand(pid: str = "1", provider: str = "hitmoz") -> Candidate:
    return Candidate(provider=provider, provider_id=pid, artist="Кино", title="Группа крови",
                     page_url="https://x.test/song/1", download_url="https://cdn.test/1.mp3")


class SlowProvider(FakeProvider):
    """A site that hangs: the search sleeps longer than its budget and must be cut off, not waited for."""

    def __init__(self, name: str, delay: float, **kw):
        super().__init__(name, **kw)
        self.delay = delay
        self.cancelled = False

    async def search(self, q, limit=10):
        self.searched += 1
        try:
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return list(self.cands)


def test_looks_unavailable():
    assert looks_unavailable("hitmoz: HTTP 403 на /search")
    assert looks_unavailable("muzofond: HTTP 503")
    assert looks_unavailable("hitmos_fm: превышено время ожидания поиска (6 с)")
    assert looks_unavailable("ytdlp: [Errno -3] Temporary failure in name resolution")
    assert not looks_unavailable("hitmoz: трек не найден")
    assert not looks_unavailable(None)


async def test_slow_provider_is_cut_off_by_its_own_budget():
    slow = SlowProvider("slow.test", delay=5)
    svc._down.pop("slow.test", None)
    t0 = time.monotonic()
    cands, err = await search_provider(slow, Q, 0, timeout_s=0.2)
    took = time.monotonic() - t0
    assert cands == [] and err and "ожидания" in err
    assert took < 2, took  # cut off, not waited out
    assert slow.cancelled
    assert svc.is_down("slow.test")  # the next track does not ask it first
    svc._down.pop("slow.test", None)


async def test_downed_provider_goes_last_and_comes_back():
    ok = FakeProvider("good.test", [cand(provider="good.test")])
    dead = FakeProvider("dead.test", [])
    dead.down = True
    from app.config import get_settings

    sources = get_settings().cfg.sources
    svc.providers.update({"good.test": ok, "dead.test": dead})
    saved = (list(sources.default), list(sources.ru))
    # the query is Russian: `sources.ru` drives the order, so both lists get the same setup
    sources.default = ["dead.test", "good.test"]
    sources.ru = ["dead.test", "good.test"]
    try:
        _, err = await search_provider(dead, Q, 0)
        assert err and svc.is_down("dead.test")
        order = [p.name for p in svc.provider_order(Q)]
        assert order == ["good.test", "dead.test"]  # healthy first, the dead one is still asked last
        svc.mark_ok("dead.test")
        assert [p.name for p in svc.provider_order(Q)] == ["dead.test", "good.test"]
    finally:
        sources.default, sources.ru = saved
        svc.providers.pop("good.test", None)
        svc.providers.pop("dead.test", None)


async def test_empty_answer_is_cached_and_not_paid_twice():
    p = FakeProvider("empty.test", [])
    svc.providers["empty.test"] = p
    svc.clear_miss()
    try:
        assert await search_provider(p, Q, 0) == ([], None)
        assert p.searched == 1
        # the same track again (another tap, another user): no seconds paid
        assert await search_provider(p, Q, 0) == ([], None)
        assert p.searched == 1
        # another track is a new search
        await search_provider(p, TrackQuery(artist="Кино", title="Спокойная ночь"), 0)
        assert p.searched == 2
        svc.clear_miss()
        await search_provider(p, Q, 0)
        assert p.searched == 3
    finally:
        svc.providers.pop("empty.test", None)
        svc.clear_miss()


async def test_miss_cache_can_be_turned_off_per_source():
    from app.config import ProviderCfg, get_settings

    p = FakeProvider("nocache.test", [])
    svc.providers["nocache.test"] = p
    get_settings().cfg.providers["nocache.test"] = ProviderCfg(miss_cache_s=0)
    svc.clear_miss()
    try:
        await search_provider(p, Q, 0)
        await search_provider(p, Q, 0)
        assert p.searched == 2
    finally:
        get_settings().cfg.providers.pop("nocache.test", None)
        svc.providers.pop("nocache.test", None)
        svc.clear_miss()


async def test_a_found_track_is_not_remembered_as_missing():
    p = FakeProvider("found.test", [cand(provider="found.test")])
    svc.providers["found.test"] = p
    svc.clear_miss()
    try:
        cands, err = await search_provider(p, Q, 0)
        assert err is None and cands
        await search_provider(p, Q, 0)
        assert p.searched == 2  # found results are never cached away
    finally:
        svc.providers.pop("found.test", None)
        svc.clear_miss()


async def test_provider_error_with_a_server_status_marks_the_source_down():
    class Blocked(FakeProvider):
        async def search(self, q, limit=10):
            self.searched += 1
            raise ProviderError(f"{self.name}: HTTP 403 на /search")

    p = Blocked("blocked.test", [])
    svc.providers["blocked.test"] = p
    svc._down.pop("blocked.test", None)
    try:
        cands, err = await search_provider(p, Q, 0)
        assert cands == [] and err and "403" in err
        assert svc.is_down("blocked.test")
    finally:
        svc.providers.pop("blocked.test", None)
        svc._down.pop("blocked.test", None)


@pytest.mark.parametrize("budget", [0.0])
async def test_zero_budget_means_unlimited(budget):
    from app.config import get_settings

    sources = get_settings().cfg.sources
    saved = sources.search_budget_s
    sources.search_budget_s = budget
    try:
        assert svc.budget() == 0.0  # the download loop then takes no deadline at all
    finally:
        sources.search_budget_s = saved
