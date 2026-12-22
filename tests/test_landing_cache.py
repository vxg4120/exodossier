"""The landing page's two expensive responses are computed once, warmed early, and never make a
visitor wait twice.

No database: the query functions are replaced with counters. ``/api/stats`` and the first
disposition page of ``/api/conflicts`` share the stale-while-revalidate memo in ``api.cache``;
every other conflicts page is computed fresh, as before.
"""

import threading
import time
from contextlib import contextmanager

import pytest
from fastapi import HTTPException

from api.cache import RefreshingCache
from api.routers import conflicts, stats

DB = object()  # the request's connection; the fakes never touch it


def open_db():
    """What a cached route is given: the connection is there for the asking (api.deps.OpenDb)."""
    return DB


def _wait_for_refresh(cache, timeout_s=5.0):
    deadline = time.monotonic() + timeout_s
    while cache.refreshing and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not cache.refreshing, "background refresh never finished"


@pytest.fixture(autouse=True)
def _cold_caches():
    stats.stats_cache.reset()
    conflicts.first_disposition_page.reset()
    yield
    _wait_for_refresh(stats.stats_cache)
    _wait_for_refresh(conflicts.first_disposition_page)
    # Reset on teardown too, so a fake value planted here never leaks into a later test file
    # whatever the run order (the old twoskies fixture got this from monkeypatch for free).
    stats.stats_cache.reset()
    conflicts.first_disposition_page.reset()


class _Counter:
    """Stands in for a query function; records every call and answers with ``value``."""

    def __init__(self, value, delay_s=0.0):
        self.value, self.delay_s, self.calls = value, delay_s, []

    def __call__(self, db, *args):
        self.calls.append((db, *args))
        time.sleep(self.delay_s)
        return self.value if not callable(self.value) else self.value()


def _fake_db(conn):
    @contextmanager
    def refresh_db():
        yield conn

    return refresh_db


# ---------------------------------------------------------------------------------------------
# /api/stats
# ---------------------------------------------------------------------------------------------
def test_stats_is_computed_once_and_served_from_memory(monkeypatch):
    compute = _Counter({"stars": 1})
    monkeypatch.setattr(stats, "catalog_stats", compute)
    assert stats.get_stats(open_db) == {"stars": 1}
    assert stats.get_stats(open_db) == {"stars": 1}
    assert compute.calls == [(DB,)]  # the first request used its own connection; the second none


def test_concurrent_cold_stats_requests_compute_once(monkeypatch):
    compute = _Counter({"stars": 1}, delay_s=0.05)
    monkeypatch.setattr(stats, "catalog_stats", compute)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(stats.get_stats(open_db))) for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(compute.calls) == 1
    assert results == [{"stars": 1}] * 4


def test_stale_stats_are_served_while_one_background_refresh_runs(monkeypatch):
    compute = _Counter({"stars": 1})
    monkeypatch.setattr(stats, "catalog_stats", compute)
    stats.get_stats(open_db)

    refresh_conn = object()
    fresh = _Counter({"stars": 2}, delay_s=0.2)
    monkeypatch.setattr(stats, "catalog_stats", fresh)
    monkeypatch.setattr(stats, "refresh_db", _fake_db(refresh_conn))
    monkeypatch.setattr(stats.stats_cache, "ttl_s", 0.0)
    started = time.monotonic()
    served = [stats.get_stats(open_db)["stars"] for _ in range(3)]
    assert served == [1, 1, 1]  # the stale numbers, immediately
    assert time.monotonic() - started < 0.15  # nobody waited on the 0.2 s refresh
    _wait_for_refresh(stats.stats_cache)
    assert fresh.calls == [(refresh_conn,)]  # three stale hits, one refresh, on its own connection
    monkeypatch.setattr(stats.stats_cache, "ttl_s", 3600.0)
    assert stats.get_stats(open_db)["stars"] == 2


def test_a_failed_stats_refresh_keeps_the_previous_numbers(monkeypatch):
    monkeypatch.setattr(stats, "catalog_stats", _Counter({"stars": 1}))
    stats.get_stats(open_db)

    def broken_db():
        raise OSError("database unreachable")

    monkeypatch.setattr(stats, "refresh_db", broken_db)
    monkeypatch.setattr(stats.stats_cache, "ttl_s", 0.0)
    assert stats.get_stats(open_db)["stars"] == 1
    _wait_for_refresh(stats.stats_cache)
    assert stats.stats_cache.value == {"stars": 1}


# ---------------------------------------------------------------------------------------------
# /api/conflicts: only the first disposition page is memoised
# ---------------------------------------------------------------------------------------------
def _page(ctype, limit, offset, total=321):
    return {
        "type": ctype,
        "rows": [{"candidate_id": offset + i} for i in range(min(limit, total - offset))],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def _fake_list(counter):
    def list_conflicts(db, ctype, limit, offset):
        counter.append((db, ctype, limit, offset))
        return _page(ctype, limit, offset)

    return list_conflicts


def test_first_disposition_page_is_fetched_once_at_full_size_and_sliced_per_request(monkeypatch):
    calls = []
    monkeypatch.setattr(conflicts, "list_conflicts", _fake_list(calls))
    overview = conflicts.get_conflicts(open_db, type="disposition", limit=3, offset=0)
    listing = conflicts.get_conflicts(open_db, type="disposition", limit=40, offset=0)
    assert calls == [(DB, "disposition", conflicts.FIRST_PAGE_ROWS, 0)]
    assert [r["candidate_id"] for r in overview["rows"]] == [0, 1, 2]
    assert (overview["limit"], overview["offset"], overview["total"]) == (3, 0, 321)
    assert len(listing["rows"]) == 40
    assert (listing["limit"], listing["offset"], listing["total"]) == (40, 0, 321)
    assert listing["type"] == "disposition"


def test_the_cached_page_is_not_mutated_by_slicing(monkeypatch):
    monkeypatch.setattr(conflicts, "list_conflicts", _fake_list([]))
    conflicts.get_conflicts(open_db, type="disposition", limit=3, offset=0)
    assert len(conflicts.first_disposition_page.value["rows"]) == conflicts.FIRST_PAGE_ROWS
    assert conflicts.first_disposition_page.value["limit"] == conflicts.FIRST_PAGE_ROWS


def test_other_pages_and_types_are_computed_fresh(monkeypatch):
    calls = []
    monkeypatch.setattr(conflicts, "list_conflicts", _fake_list(calls))
    conflicts.get_conflicts(open_db, type="disposition", limit=40, offset=40)
    conflicts.get_conflicts(open_db, type="disposition", limit=40, offset=40)
    conflicts.get_conflicts(open_db, type="radius", limit=40, offset=0)
    conflicts.get_conflicts(open_db, type="teff", limit=3, offset=0)
    assert calls == [
        (DB, "disposition", 40, 40),
        (DB, "disposition", 40, 40),
        (DB, "radius", 40, 0),
        (DB, "teff", 3, 0),
    ]
    assert conflicts.first_disposition_page.value is None


def test_an_unknown_type_is_still_a_422_before_any_query(monkeypatch):
    """Bad input is 422 everywhere now (it was 400 here and 422 for limit on the same route)."""
    calls = []
    monkeypatch.setattr(conflicts, "list_conflicts", _fake_list(calls))
    with pytest.raises(HTTPException) as exc:
        conflicts.get_conflicts(open_db, type="mass", limit=3, offset=0)
    assert exc.value.status_code == 422
    assert calls == []


# ---------------------------------------------------------------------------------------------
# warm-up (what the FastAPI lifespan runs at start)
# ---------------------------------------------------------------------------------------------
def test_warm_computes_on_a_thread_and_a_request_arriving_meanwhile_waits_for_it():
    refreshes, requests = [], []

    def refresh():
        refreshes.append(1)
        time.sleep(0.1)
        return "warm"

    cache = RefreshingCache("t", 3600.0, refresh)
    warming = cache.warm()
    time.sleep(0.02)  # the warm-up is now mid-computation
    assert cache.get(lambda: requests.append(1) or "cold") == "warm"
    warming.join()
    assert (refreshes, requests) == ([1], [])


def test_a_failed_warm_up_leaves_the_first_request_to_compute_cold():
    def refresh():
        raise OSError("database unreachable")

    cache = RefreshingCache("t", 3600.0, refresh)
    cache.warm().join()
    assert cache.value is None
    assert cache.get(lambda: "cold") == "cold"


class _CountedLock:
    """A lock that says how many have come to it, whether they hold it or wait for it."""

    def __init__(self):
        self.lock, self.arrived = threading.Lock(), threading.Semaphore(0)

    def __enter__(self):
        self.arrived.release()
        self.lock.acquire()

    def __exit__(self, *exc):
        self.lock.release()


def test_requests_queued_behind_a_failed_computation_fail_with_it():
    """With the database unreachable each attempt takes seconds to give up. Tried one after the
    other, the last of a burst would wait for all of them, and hold a thread meanwhile."""
    calls, answers, release = [], [], threading.Event()

    def compute():
        calls.append(1)
        release.wait(5)
        raise OSError("database unreachable")

    def request():
        try:
            cache.get(compute)
        except OSError as exc:
            answers.append(str(exc))

    cache = RefreshingCache("t", 3600.0, compute)
    cache._cold = _CountedLock()
    threads = [threading.Thread(target=request) for _ in range(5)]
    for t in threads:
        t.start()
    for _ in threads:
        assert cache._cold.arrived.acquire(timeout=5)
    release.set()
    for t in threads:
        t.join(5)
    assert answers == ["database unreachable"] * 5
    assert len(calls) == 1
    assert cache.get(lambda: "back") == "back"  # the next request tries for itself


def test_a_refresh_overtaken_by_a_rebuild_is_done_again():
    """Readers no longer wait for the nightly rebuild, so a scan can begin on the old graph and
    end after expire(). Its result must not pass for the new graph for a whole TTL."""
    graph, scanning, finish = ["old"], threading.Event(), threading.Event()

    def scan():
        seen = graph[0]
        scanning.set()
        assert finish.wait(5)
        return seen

    cache = RefreshingCache("sitemap", 3600.0, scan)
    cache.get(lambda: "older")
    cache.expire()
    assert cache.get(scan) == "older"  # and one refresh starts
    assert scanning.wait(5)
    graph[0] = "new"
    cache.expire()
    finish.set()
    _wait_for_refresh(cache)
    assert cache.get(scan) == "old"  # better than nothing, and asked for again
    _wait_for_refresh(cache)
    assert cache.get(scan) == "new"


def test_keep_warm_recomputes_on_the_ttl_without_any_request():
    """A quiet site must not serve last night's counts to the first visitor of the day: with
    keep_warm the warm-up thread recomputes every TTL on its own, no request needed."""
    refreshes = []

    def refresh():
        refreshes.append(time.monotonic())
        return len(refreshes)

    cache = RefreshingCache("t", 0.05, refresh)
    cache.warm(keep_warm=True)
    deadline = time.monotonic() + 2.0
    while len(refreshes) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(refreshes) >= 3, "the keep-warm loop did not recompute on the TTL"
    # The served value is the latest completed refresh, or the one before it if a refresh is
    # mid-flight at the moment of reading.
    assert cache.value in (len(refreshes), len(refreshes) - 1)
