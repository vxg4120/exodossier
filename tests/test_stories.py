"""The landing's list of new planets on real snapshots (api/stories.py): planted pulls of NASA's two
planet tables, inside a transaction that is rolled back. The arithmetic alone is tested in
test_stories_cache.py."""

import pytest
from psycopg.rows import dict_row

from api import stories as st
from tests.archive_rows import land

JULY, DEC_1, DEC_5, DEC_20, DEC_21, DEC_22 = (
    "2026-07-15", "2026-12-01", "2026-12-05", "2026-12-20", "2026-12-21", "2026-12-22")
CONFIRMED = "Published Confirmed"

# When each planet joined the list, and the archive's rows about it.
JOINED = {"51 Peg b": JULY, "HD 112987 b": DEC_5, "TOI-1699 A b": DEC_20}
PAPERS = [
    {"pl_name": "51 Peg b", "soltype": CONFIRMED, "releasedate": "2014-05-14"},
    {"pl_name": "HD 112987 b", "soltype": CONFIRMED, "releasedate": "2026-12-03"},
    {"pl_name": "TOI-1699 A b", "soltype": CONFIRMED, "releasedate": "2026-12-18"},
    {"pl_name": "TOI-1699 A b", "soltype": CONFIRMED, "releasedate": "2026-12-17"},
    # from when it was a candidate, inside the interval in which it joined the list
    {"pl_name": "TOI-1699 A b", "soltype": "TESS Project Candidate", "releasedate": "2026-12-06"},
]


@pytest.fixture
def snapshots(empty_catalog):
    """Every pull from July 15 to December 22, by day."""
    runs = {}
    for day in (JULY, DEC_1, DEC_5, DEC_20, DEC_21, DEC_22):
        runs[day] = land(empty_catalog, "pscomppars",
                         *({"pl_name": p} for p, joined in JOINED.items() if joined <= day))
        empty_catalog.execute("UPDATE ingest_run SET started_at = %(at)s, finished_at = %(at)s "
                              "WHERE ingest_run_id = %(run)s",
                              {"at": f"{day} 07:16+00", "run": runs[day]})
    land(empty_catalog, "ps", *PAPERS)
    return runs


def _confirmed(conn) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        return st._confirmed(cur, st._snapshots(cur)["pscomppars"])


def _dates(confirmed: dict) -> list[tuple]:
    return [(p["pl_name"], p["released"], p["last_absent"], p["first_seen"])
            for p in confirmed["newest"]]


@pytest.mark.db
def test_a_new_planet_keeps_its_date_while_the_snapshots_are_pruned(snapshots, empty_catalog):
    """The list gave every planet the date of the oldest snapshot left that has it. Only the newest
    three and the first of each month are kept, so that date moved forward night after night."""
    assert _dates(_confirmed(empty_catalog)) == [
        ("TOI-1699 A b", "2026-12-17", DEC_5, DEC_20), ("HD 112987 b", "2026-12-03", DEC_1, DEC_5)]
    empty_catalog.execute("DELETE FROM raw_pscomppars WHERE ingest_run_id = %s",
                          (snapshots[DEC_5],))
    assert _dates(_confirmed(empty_catalog)) == [
        ("TOI-1699 A b", "2026-12-17", DEC_1, DEC_20), ("HD 112987 b", "2026-12-03", DEC_1, DEC_20)]


@pytest.mark.db
def test_a_pull_from_before_the_release_dates_leaves_the_range(snapshots, empty_catalog):
    empty_catalog.execute("UPDATE raw_ps SET extra = extra - 'releasedate'")
    assert _dates(_confirmed(empty_catalog)) == [
        ("TOI-1699 A b", None, DEC_5, DEC_20), ("HD 112987 b", None, DEC_1, DEC_5)]


@pytest.mark.db
def test_a_release_after_the_planet_was_listed_is_a_correction_not_an_arrival(
    snapshots, empty_catalog
):
    empty_catalog.execute(
        "UPDATE raw_ps SET extra = jsonb_set(extra, '{releasedate}', '\"2026-12-10\"') "
        "WHERE pl_name = 'HD 112987 b'")  # on the list since December 5
    assert _dates(_confirmed(empty_catalog))[1] == ("HD 112987 b", None, DEC_1, DEC_5)


@pytest.mark.db
def test_the_empty_payload_has_every_key_of_a_full_one(snapshots, empty_catalog):
    assert set(st.empty_stories()["confirmed"]) == set(_confirmed(empty_catalog))
