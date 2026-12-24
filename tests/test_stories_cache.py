"""The landing page's stories: memoised like /api/stats, and the snapshot arithmetic behind them.

No database: the query function is replaced with a counter, and the pure helpers in
``api.stories`` take plain values.
"""

import datetime as dt
import threading
import time
from contextlib import contextmanager

import pytest

from api import stories as st
from api.routers import stories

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
def _cold_cache():
    stories.stories_cache.reset()
    yield
    _wait_for_refresh(stories.stories_cache)
    stories.stories_cache.reset()


class _Counter:
    def __init__(self, value, delay_s=0.0):
        self.value, self.delay_s, self.calls = value, delay_s, []

    def __call__(self, db, *args):
        self.calls.append((db, *args))
        time.sleep(self.delay_s)
        return self.value


def _fake_db(conn):
    @contextmanager
    def refresh_db():
        yield conn

    return refresh_db


# ---------------------------------------------------------------------------------------------
# the cache
# ---------------------------------------------------------------------------------------------
def test_stories_are_computed_once_and_served_from_memory(monkeypatch):
    compute = _Counter({"as_of": "2026-10-15"})
    monkeypatch.setattr(stories, "catalog_stories", compute)
    assert stories.get_stories(open_db) == {"as_of": "2026-10-15"}
    assert stories.get_stories(open_db) == {"as_of": "2026-10-15"}
    assert compute.calls == [(DB,)]


def test_concurrent_cold_stories_requests_compute_once(monkeypatch):
    compute = _Counter({"as_of": "2026-10-15"}, delay_s=0.05)
    monkeypatch.setattr(stories, "catalog_stories", compute)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(stories.get_stories(open_db)))
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(compute.calls) == 1
    assert results == [{"as_of": "2026-10-15"}] * 4


def test_stale_stories_are_served_while_one_background_refresh_runs(monkeypatch):
    monkeypatch.setattr(stories, "catalog_stories", _Counter({"as_of": "2026-10-14"}))
    stories.get_stories(open_db)

    refresh_conn = object()
    fresh = _Counter({"as_of": "2026-10-15"}, delay_s=0.2)
    monkeypatch.setattr(stories, "catalog_stories", fresh)
    monkeypatch.setattr(stories, "refresh_db", _fake_db(refresh_conn))
    monkeypatch.setattr(stories.stories_cache, "ttl_s", 0.0)
    started = time.monotonic()
    served = [stories.get_stories(open_db)["as_of"] for _ in range(3)]
    assert served == ["2026-10-14"] * 3
    assert time.monotonic() - started < 0.15
    _wait_for_refresh(stories.stories_cache)
    assert fresh.calls == [(refresh_conn,)]
    monkeypatch.setattr(stories.stories_cache, "ttl_s", 3600.0)
    assert stories.get_stories(open_db)["as_of"] == "2026-10-15"


def test_a_failed_stories_refresh_keeps_the_previous_payload(monkeypatch):
    monkeypatch.setattr(stories, "catalog_stories", _Counter({"as_of": "2026-10-14"}))
    stories.get_stories(open_db)

    def broken_db():
        raise OSError("database unreachable")

    monkeypatch.setattr(stories, "refresh_db", broken_db)
    monkeypatch.setattr(stories.stories_cache, "ttl_s", 0.0)
    assert stories.get_stories(open_db)["as_of"] == "2026-10-14"
    _wait_for_refresh(stories.stories_cache)
    assert stories.stories_cache.value == {"as_of": "2026-10-14"}


class _Raises:
    def __init__(self):
        self.calls = 0

    def __call__(self, db, *args):
        self.calls += 1
        raise st.SnapshotsUnavailable("the newest TOI snapshot has no TOIs")


def test_a_refresh_that_finds_empty_snapshots_keeps_the_previous_payload(monkeypatch):
    """A TRUNCATE committed mid-refresh makes the raw tables read as empty: the compute raises,
    and the cache keeps the payload it has instead of replacing it with zeros."""
    monkeypatch.setattr(stories, "catalog_stories", _Counter({"as_of": "2026-10-14"}))
    stories.get_stories(open_db)

    empty = _Raises()
    monkeypatch.setattr(stories, "catalog_stories", empty)
    monkeypatch.setattr(stories, "refresh_db", _fake_db(object()))
    monkeypatch.setattr(stories.stories_cache, "ttl_s", 0.0)
    assert stories.get_stories(open_db)["as_of"] == "2026-10-14"
    _wait_for_refresh(stories.stories_cache)
    assert empty.calls == 1
    assert stories.stories_cache.value == {"as_of": "2026-10-14"}


def test_a_cold_start_with_empty_snapshots_serves_the_empty_payload_uncached(monkeypatch):
    empty = _Raises()
    monkeypatch.setattr(stories, "catalog_stories", empty)
    out = stories.get_stories(open_db)
    assert out == st.empty_stories()
    assert out["as_of"] is None and out["confirmed"]["series"] == []
    assert out["toi_verdicts"]["transitions"] == [] and out["toi_mix"] == []
    assert stories.stories_cache.value is None  # not cached: the next request computes again
    stories.get_stories(open_db)
    assert empty.calls == 2


class _FakeCursor:
    """Answers each fetchall with the next queued result; records every statement."""

    def __init__(self, results):
        self.results, self.sql = list(results), []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.sql.append(sql)

    def fetchall(self):
        return self.results.pop(0)


class _FakeConn:
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur


TOI_SNAPS = [{"run": 7, "date": "2026-07-15"}, {"run": 2018, "date": "2026-10-15"}]


@pytest.mark.parametrize("missing", ["pscomppars", "toi"])
def test_catalog_stories_raises_when_a_source_has_no_snapshot(monkeypatch, missing):
    snaps = {"pscomppars": SNAPS, "toi": TOI_SNAPS, missing: []}
    monkeypatch.setattr(st, "_snapshots", lambda cur: snaps)
    cur = _FakeCursor([])
    with pytest.raises(st.SnapshotsUnavailable, match=missing):
        st.catalog_stories(_FakeConn(cur))
    assert "REPEATABLE READ" in cur.sql[0]


def test_an_empty_pscomppars_snapshot_raises():
    # run 2017 reads as empty (a TRUNCATE committed after the snapshot list was read)
    cur = _FakeCursor([[{"ingest_run_id": r["run"], "n": 6000} for r in SNAPS[:-1]]])
    with pytest.raises(st.SnapshotsUnavailable, match="pscomppars"):
        st._confirmed(cur, SNAPS)


def test_an_empty_newest_toi_snapshot_raises():
    cur = _FakeCursor([[]])  # the disposition mix of the newest run: no rows
    with pytest.raises(st.SnapshotsUnavailable, match="TOI"):
        st._toi(cur, TOI_SNAPS[-1:])


@pytest.mark.filterwarnings(r"ignore:Using `httpx`")
def test_the_lifespan_warms_the_stories_cache(monkeypatch):
    from fastapi.testclient import TestClient

    from api import main, roman
    from api.routers import conflicts, papers, sitemap, stats

    # every warmer is replaced: a real one would go on computing after this test, and the answer
    # would land in the cache under a later one
    warmed = []
    for cache in (stats.stats_cache, conflicts.first_disposition_page, stories.stories_cache,
                  papers.papers_cache, sitemap.sitemap_cache, roman.summary_cache, roman.sky_cache):
        monkeypatch.setattr(cache, "warm", lambda keep_warm=False, c=cache: warmed.append(
            (c.name, keep_warm)))
    with TestClient(main.app):
        pass
    assert len(warmed) == 7 and {("stories", True), ("papers", True)} <= set(warmed)
    # without these the first visitor to /roman after a rebuild got the numbers of the visit before
    assert {("roman", True), ("roman.sky", True)} <= set(warmed)


# ---------------------------------------------------------------------------------------------
# snapshot arithmetic
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("radius", "label"),
    [
        (None, "No measured radius"),
        (0.94, "Earth-size"),
        (1.25, "Super-Earth"),
        (1.99, "Super-Earth"),
        (2.0, "Sub-Neptune"),
        (4.0, "Neptune-size"),
        (6.0, "Giant"),
        (13.5, "Giant"),
    ],
)
def test_radius_bins_follow_the_spec_edges(radius, label):
    assert st.radius_bin(radius) == label


def test_size_bins_keep_every_bin_in_order_with_zeros():
    out = st.size_bins([0.9, 2.5, 2.6, None])
    assert [b["bin"] for b in out] == [
        "Earth-size", "Super-Earth", "Sub-Neptune", "Neptune-size", "Giant", "No measured radius",
    ]
    assert [b["count"] for b in out] == [1, 0, 2, 0, 0, 1]


def test_alert_months_are_fifteen_with_gaps_as_zero_and_the_current_month_partial():
    out = st.fill_months({"2025-08": 10, "2026-10": 3}, dt.date(2026, 10, 15))
    assert len(out) == 15
    assert (out[0]["month"], out[-1]["month"]) == ("2025-08", "2026-10")
    assert out[0]["count"] == 10 and out[1] == {"month": "2025-09", "count": 0, "partial": False}
    assert out[-1] == {"month": "2026-10", "count": 3, "partial": True}
    assert sum(r["partial"] for r in out) == 1


def test_month_window_crosses_the_year():
    assert st.month_window(dt.date(2026, 2, 1), 4) == ["2025-11", "2025-12", "2026-01", "2026-02"]


SNAPS = [
    {"run": 6, "date": "2026-07-15"},
    {"run": 1111, "date": "2026-08-01"},
    {"run": 1849, "date": "2026-10-01"},
    {"run": 1993, "date": "2026-10-13"},
    {"run": 2017, "date": "2026-10-15"},
]


def test_this_month_is_measured_from_the_first_snapshot_of_the_newest_month():
    assert st.month_baseline(SNAPS)["date"] == "2026-10-01"


def test_on_the_first_of_the_month_this_month_falls_back_to_the_snapshot_before():
    assert st.month_baseline(SNAPS[:3])["date"] == "2026-08-01"


def test_one_snapshot_has_no_month_baseline():
    assert st.month_baseline(SNAPS[:1]) is None


def test_two_pulls_on_one_date_leave_one_point_the_newest():
    snaps = [
        {"run": 6, "date": "2026-07-15"},
        {"run": 2016, "date": "2026-10-15"},
        {"run": 2017, "date": "2026-10-15"},
    ]
    assert st.one_per_date(snaps) == [snaps[0], snaps[2]]
    assert st.one_per_date(SNAPS) == SNAPS


RUNS = [6, 1111, 1849, 2017]
# only the names missing from some snapshot reach Python
PARTIAL = {
    "CD-35 2722 b": [6, 1111],  # renamed on Oct 1
    "CD-35 2722 B b": [1849, 2017],
    "NGTS-39 b": [1111, 1849, 2017],
    "TOI-2158 c": [2017],
}


def test_membership_changes_per_snapshot():
    steps = st.membership_changes(PARTIAL, RUNS)
    assert steps[0] == {"added": [], "removed": []}
    assert steps[1] == {"added": ["NGTS-39 b"], "removed": []}
    assert steps[2] == {"added": ["CD-35 2722 B b"], "removed": ["CD-35 2722 b"]}
    assert steps[3] == {"added": ["TOI-2158 c"], "removed": []}


def test_diff_names_counts_a_departure_as_removed_not_hidden():
    added, removed = st.diff_names(PARTIAL, 6, 2017)
    assert added == ["CD-35 2722 B b", "NGTS-39 b", "TOI-2158 c"]
    assert removed == ["CD-35 2722 b"]


def test_first_seen_is_the_earliest_snapshot_date():
    dates = {6: "2026-07-15", 1111: "2026-08-01", 1849: "2026-10-01", 2017: "2026-10-15"}
    assert st.first_seen([1849, 2017], dates) == "2026-10-01"
    assert st.last_absent("2026-10-01", dates) == "2026-08-01"


def _arrival(name, released, first_seen="2026-12-20"):
    return {"pl_name": name, "released": released, "first_seen": first_seen}


def test_a_release_date_counts_when_the_snapshots_agree_with_it():
    """Real cases: KOI-319 b joined on August 20, 2026, ten years after a paper on it was entered,
    and TOI-4499 b joined on October 8 and has had a December date since a correction."""
    assert st.release_day(["2016-07-28", "2026-08-20"], "2026-08-01", "2026-09-01") == "2026-08-20"
    assert st.release_day(["2026-12-03"], "2026-10-01", "2026-11-01") is None
    # the archive releases later in the day than the nightly pull runs
    assert st.release_day(["2026-12-17"], "2026-12-17", "2026-12-18") == "2026-12-17"
    assert st.release_day([], "2026-12-17", "2026-12-18") is None


def test_newest_arrivals_go_by_the_release_and_count_what_a_day_loses_to_the_cut():
    names = [f"TOI-{n} b" for n in range(1001, 1017)]
    tied = [_arrival(n, "2026-12-17") for n in reversed(names)]
    older = [_arrival("HD 1 b", "2026-12-03"), _arrival("HD 2 b", "2026-12-10")]
    shown, more = st.newest_arrivals(older + tied)
    assert [r["pl_name"] for r in shown] == names[:12] and more == 4

    shown, more = st.newest_arrivals(older + tied[:11])
    assert [r["pl_name"] for r in shown][-2:] == ["TOI-1016 b", "HD 2 b"]
    assert more == 0  # the one left out is of another day


def test_newest_arrivals_fall_back_to_the_snapshots_without_a_release_date():
    shown, _ = st.newest_arrivals([
        _arrival("A b", None, "2026-12-01"), _arrival("C b", None), _arrival("B b", "2026-12-18")])
    assert [r["pl_name"] for r in shown] == ["C b", "B b", "A b"]
    assert st.newest_arrivals([]) == ([], 0)


def test_the_planets_left_out_are_counted_with_the_kind_of_date_the_list_ends_on():
    """NASA releases on Thursdays, and so does the odd month begin: October 1, 2026. The page says
    of the ones left out that they 'were released on October 1' or 'arrived between' two snapshots,
    whichever is true of the last one listed, so the two must not be added up."""
    released = [_arrival(f"HD {n} b", "2026-10-01", "2026-11-01") for n in range(100, 114)]
    by_october = [_arrival(f"{name} b", None, "2026-10-01") for name in ("Gaia-9001", "TOI-9001")]
    shown, more = st.newest_arrivals(by_october + released)
    assert {r["released"] for r in shown} == {"2026-10-01"} and more == 2

    shown, more = st.newest_arrivals(by_october + released[:11])
    assert shown[-1]["pl_name"] == "Gaia-9001 b" and more == 1


def test_the_page_is_as_old_as_the_older_of_its_two_sources(monkeypatch):
    """With ExoFOP down for a month the figures still said they were tonight's."""
    monkeypatch.setattr(st, "_snapshots", lambda cur: {
        "pscomppars": [{"run": 9, "date": "2026-12-22"}],
        "toi": [{"run": 5, "date": "2026-11-20"}],
    })
    monkeypatch.setattr(st, "_confirmed", lambda cur, snaps: {})
    monkeypatch.setattr(st, "_toi", lambda cur, snaps: {})
    no_papers = _FakeCursor([[]])
    assert st.catalog_stories(_FakeConn(no_papers))["as_of"] == "2026-11-20"


ROWS = [
    {"pl_name": "TOI-6662 b", "host": "TOI-6662", "facility": "TESS", "radius_re": 0.94,
     "period_days": 0.29},
    {"pl_name": "TOI-2158 c", "host": "TOI-2158", "facility": "Multiple Facilities",
     "radius_re": 13.5, "period_days": 414.5},
    {"pl_name": "Elias 2-24 b", "host": "Elias 2-24", "facility": None, "radius_re": 13.2,
     "period_days": None},
]


def test_records_skip_unknown_values():
    assert st.record(ROWS, "radius_re", largest=False)["pl_name"] == "TOI-6662 b"
    assert st.record(ROWS, "period_days", largest=False)["value"] == 0.29
    longest = st.record(ROWS, "period_days", largest=True)
    assert (longest["pl_name"], longest["value"]) == ("TOI-2158 c", 414.5)
    assert st.record([], "radius_re", largest=False) is None


def test_facility_counts_rank_by_count_and_name_an_unknown_facility():
    out = st.facility_counts(ROWS + [dict(ROWS[0], pl_name="TOI-1 b")])
    assert out[0] == {"facility": "TESS", "count": 2}
    assert {"facility": "Unknown facility", "count": 1} in out


def test_transitions_sort_by_count_then_codes_with_blank_dispositions_allowed():
    rows = [
        {"from": "PC", "to": "FP", "count": 57},
        {"from": None, "to": "KP", "count": 1},
        {"from": "PC", "to": "CP", "count": 79},
        {"from": "APC", "to": "CP", "count": 1},
    ]
    assert [(t["from"], t["to"]) for t in st.sort_transitions(rows)] == [
        ("PC", "CP"), ("PC", "FP"), (None, "KP"), ("APC", "CP"),
    ]
