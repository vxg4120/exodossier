"""What the API answers while the database is down, starting, locked or too slow.

The answers in memory (api/cache.py) go out as if nothing had happened; everything else is a 503
that says when to ask again, not a 500. No database: ``get_conn`` is replaced.
"""

import warnings

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import api.deps  # noqa: E402
from api.main import app  # noqa: E402
from api.routers import conflicts, papers, search, stats, stories  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")

CACHED = {
    "/api/stats": stats.stats_cache,
    "/api/stories": stories.stories_cache,
    "/api/papers": papers.papers_cache,
    "/api/conflicts?type=disposition&limit=12": conflicts.first_disposition_page,
}
PAGE = {"type": "disposition", "rows": [{"candidate_id": i} for i in range(200)], "total": 321,
        "limit": 200, "offset": 0}


@pytest.fixture(autouse=True)
def _down(monkeypatch):
    """Nothing can be connected to, and nothing is in memory yet."""
    def get_conn(**kwargs):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(api.deps, "get_conn", get_conn)
    for cache in CACHED.values():
        cache.reset()
    yield
    for cache in CACHED.values():
        cache.reset()


def test_what_is_in_memory_is_served_while_the_database_is_down():
    stats.stats_cache.get(lambda: {"stars": 1})
    stories.stories_cache.get(lambda: {"as_of": "2026-12-22"})
    papers.papers_cache.get(lambda: {"changed": []})
    conflicts.first_disposition_page.get(lambda: PAGE)
    client = TestClient(app)
    answers = {path: client.get(path) for path in CACHED}
    assert {path: r.status_code for path, r in answers.items()} == dict.fromkeys(CACHED, 200)
    assert [r.json() for r in answers.values()] == [
        {"stars": 1}, {"as_of": "2026-12-22"}, {"changed": []},
        {**PAGE, "rows": PAGE["rows"][:12], "limit": 12}]


def test_with_nothing_in_memory_the_answer_is_a_503_that_says_when_to_ask_again():
    client = TestClient(app)
    for path in [*CACHED, "/api/conflicts?type=radius", "/api/conflicts?offset=40",
                 "/api/target/TOI-700%20d", "/api/search?q=TRAPPIST-1"]:
        r = client.get(path)
        assert (r.status_code, r.headers["retry-after"]) == (503, "10"), path
        assert r.json() == {"detail": "the catalog is unavailable"}


@pytest.mark.parametrize("error", [
    psycopg.errors.ConnectionTimeout, psycopg.errors.CannotConnectNow,
    psycopg.errors.AdminShutdown, psycopg.errors.LockNotAvailable, psycopg.errors.QueryCanceled])
def test_every_way_of_giving_up_is_the_same_503(monkeypatch, error):
    def give_up(db, q, limit):
        raise error("given up")

    monkeypatch.setitem(app.dependency_overrides, api.deps.get_db, lambda: None)
    monkeypatch.setattr(search, "search_targets", give_up)
    assert TestClient(app).get("/api/search?q=TRAPPIST-1").status_code == 503


def test_a_bad_request_is_still_told_so():
    assert TestClient(app).get("/api/conflicts?type=mass").status_code == 422


def test_overriding_the_connection_reaches_the_routes_that_open_it_late(monkeypatch):
    """The API tests put their own transaction in the place of get_db (tests/test_api_*.py)."""
    planted, closed = object(), []

    def get_planted():
        yield planted
        closed.append(True)

    monkeypatch.setitem(app.dependency_overrides, api.deps.get_db, get_planted)
    monkeypatch.setattr(stats, "catalog_stats", lambda db: {"planted": db is planted})
    client = TestClient(app)
    assert client.get("/api/stats").json() == {"planted": True}
    assert closed == [True]
    assert client.get("/api/stats").json() == {"planted": True}
    assert closed == [True]  # from memory: the second request opened nothing
