"""The Roman loader (ingest/roman.py) against a stand-in for MAST's search service.

The stand-in answers the requests the loader really makes (conditions, columns, pages, counts)
from a list of files, so these tests cover what is asked for as well as what is kept.
"""

import datetime as dt
import re

import pytest
import requests

from ingest import roman, runlog

DAY = "2026-11-09T11:58:00.5170000"
SQUARE = "POLYGON ICRS  {0} {1} {2} {1} {2} {3} {0} {3}"


def _outline(ra, dec, half=0.06):
    return SQUARE.format(ra - half, dec - half, ra + half, dec + half)


def _files(exposure, visit, ra, dec, *, start=DAY, made="2026-12-08T10:00:00.0000000",
           level="1, 2", access="PUBLIC", program=1087, detectors=(1, 2)):
    """MAST's rows for one exposure: one file set per detector, WFI02 0.2 deg east of WFI01."""
    return [
        {
            "fileSetName": f"{exposure}_wfi{n:02d}_f146", "detector": f"WFI{n:02d}",
            "exposure_type": "WFI_IMAGE", "productLevel": level, "program": program,
            "program_title": "Kepler mega tile", "program_category": "COM",
            "optical_element": "F146", "exposure_start_time": start, "exposure_time": 54.7,
            "ra": ra, "dec": dec, "pa_aperture": 61.03, "access": access, "visit_id": visit,
            "filedate": made, "s_region": _outline(ra + 0.2 * (n - 1), dec),
        }
        for n in detectors
    ]


class _Answer:
    def __init__(self, payload, status=200):
        self.payload, self.status_code, self.content = payload, status, b"x" * 100

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self.payload


class FakeMast:
    """MAST's search over ``files``; ``failures`` are answers to give before the real ones."""

    def __init__(self, files, failures=()):
        self.files, self.failures, self.asked = files, list(failures), []

    @staticmethod
    def _matches(row, condition):
        ((column, wanted),) = condition.items()
        if wanted.startswith(">"):
            return row[column] > wanted[1:]
        return str(row[column]) in wanted.split(",")

    def post(self, url, json, timeout, headers):
        assert url == roman.SEARCH_URL and timeout == runlog.TIMEOUT_S
        assert headers == {"User-Agent": runlog.USER_AGENT}
        self.asked.append(json)
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        found = [f for f in self.files if all(self._matches(f, c) for c in json["conditions"])]
        if json.get("count_only"):
            return _Answer({"totalResults": len(found)})
        assert json["sort_by"] == ["fileSetName"], "pages only add up when they are sorted"
        found.sort(key=lambda f: f["fileSetName"])
        page = found[json["offset"]:json["offset"] + json["limit"]]
        return _Answer({"results": [{c: f[c] for c in json["select_cols"]} for f in page]})


def _mast(files, failures=()):
    return roman.MastSearch(session=FakeMast(files, failures), pause_s=0)


@pytest.fixture
def stand_in(monkeypatch):
    """``stand_in(files, failures)``: the pulls below talk to this MAST instead of the real one."""
    def use(files, failures=()):
        mast = _mast(files, failures)
        monkeypatch.setattr(roman, "MastSearch", lambda: mast)
        return mast

    return use


# ---- reading MAST's columns ------------------------------------------------------------------


def test_times_are_utc_to_the_microsecond():
    assert roman.parse_time(DAY) == dt.datetime(2026, 11, 9, 11, 58, 0, 517000, tzinfo=dt.UTC)
    assert roman.parse_time("2026-11-09T11:58:00").tzinfo is dt.UTC
    assert roman.parse_time("2026-11-09T11:58:00.5Z").microsecond == 500000


def test_an_outline_is_four_corners_and_nothing_else():
    assert roman.parse_corners("POLYGON ICRS  1 2 3 4 5 6 7 8") == [1, 2, 3, 4, 5, 6, 7, 8]
    for other in (None, "", "CIRCLE ICRS 1 2 3", "POLYGON ICRS 1 2 3 4 5 6",
                  "POLYGON FK5 1 2 3 4 5 6 7 8", "POLYGON ICRS 1 2 3 4 5 6 7 north"):
        assert roman.parse_corners(other) is None


def test_an_exposure_is_calibrated_once_a_level_2_product_exists():
    def calibrated(level):
        row = _files("r0108701001001001001_0001", "0108701001001001001", 290, 44, level=level)[0]
        return roman.parse_exposure(row)["calibrated"]

    assert calibrated("1, 2") is True and calibrated("2") is True
    assert calibrated("1") is False
    assert calibrated("12") is False  # a two is not in every number that has one


def test_exposures_share_a_pointing_by_place_angle_and_day():
    noon = dt.datetime(2026, 11, 9, 12, tzinfo=dt.UTC)
    here = roman.pointing_key(290.0, 44.0, 61.03, noon)
    assert roman.pointing_key(290.0001, 44.0001, 61.02, noon + dt.timedelta(hours=3)) == here
    # the published detector layout moved between days, so a pointing never spans two
    assert roman.pointing_key(290.0, 44.0, 61.03, noon + dt.timedelta(days=1)) != here
    assert roman.pointing_key(290.002, 44.0, 61.03, noon) != here
    assert roman.pointing_key(290.0, 44.0, 61.5, noon) != here


def test_a_name_of_another_shape_is_refused_not_guessed():
    row = _files("r0108701001001001001_0001", "v", 290, 44)[0]
    with pytest.raises(roman.RomanSearchError, match="unexpected Roman file name"):
        roman.parse_exposure({**row, "fileSetName": "p_visit_full_coadd"})


# ---- the search client -----------------------------------------------------------------------


def test_a_list_longer_than_a_page_is_read_to_its_end(monkeypatch):
    monkeypatch.setattr(roman, "PAGE", 3)
    files = [f for n in range(7) for f in _files(f"r01_{n:04d}", "01", 290, 44, detectors=(1,))]
    mast = _mast(files)
    names = [r["fileSetName"] for r in mast.rows(roman.EXPOSURES, ["fileSetName"])]
    assert names == [f["fileSetName"] for f in files]
    assert [a["offset"] for a in mast.session.asked] == [0, 3, 6]
    assert mast.bytes == 300


def test_a_dropped_connection_or_a_server_error_is_tried_again():
    files = _files("r01_0001", "01", 290, 44)
    mast = _mast(files, [requests.ConnectionError("reset"), _Answer({}, 502)])
    assert mast.count(roman.EXPOSURES) == 1
    assert len(mast.session.asked) == 3


def test_a_refused_request_is_not_repeated_and_a_dead_service_is_given_up_on():
    mast = _mast([], [_Answer({}, 422)])
    with pytest.raises(requests.HTTPError):
        mast.count(roman.EXPOSURES)
    assert len(mast.session.asked) == 1

    mast = _mast([], [_Answer({}, 503)] * roman.TRIES)
    with pytest.raises(requests.HTTPError):
        mast.count(roman.EXPOSURES)
    assert len(mast.session.asked) == roman.TRIES


@pytest.mark.parametrize("payload", [{}, {"results": None}, {"message": "maintenance"}])
def test_an_answer_that_is_not_a_page_is_an_error_not_an_empty_list(payload):
    with pytest.raises(roman.RomanSearchError):
        list(_mast([], [_Answer(payload)]).rows(roman.EXPOSURES, ["fileSetName"]))
    with pytest.raises(roman.RomanSearchError):
        _mast([], [_Answer(payload)]).count(roman.EXPOSURES)


# ---- keeping the list level ------------------------------------------------------------------


def _run(conn) -> int:
    return conn.execute(
        "INSERT INTO ingest_run (source, endpoint, started_at, status) "
        "VALUES ('t', 't', now(), 'ok') RETURNING ingest_run_id"
    ).fetchone()[0]


def _names(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT exposure_name FROM roman_exposure")}


A = _files("r0108701001001001001_0001", "0108701001001001001", 290.0, 44.0)
B = _files("r0108701001001001001_0002", "0108701001001001001", 290.0, 44.0)
C = _files("r0104301001001001001_0001", "0104301001001001001", 268.0, -29.0, program=1043,
           made="2026-12-14T10:00:00.0000000")


@pytest.mark.db
def test_the_first_pull_reads_everything_and_the_next_only_what_is_new(empty_catalog):
    run = _run(empty_catalog)
    mast = _mast([*A, *B, *C])
    assert roman.sync_exposures(empty_catalog, mast, run) == (3, "whole list")
    assert _names(empty_catalog) == {"r0108701001001001001_0001", "r0108701001001001001_0002",
                                "r0104301001001001001_0001"}
    # one row per exposure (not per detector), and the repeated pointing is stored once
    assert empty_catalog.execute("SELECT count(*) FROM roman_pointing").fetchone()[0] == 2
    assert empty_catalog.execute(
        "SELECT program, filter, exposure_s::float8, calibrated, access FROM roman_exposure "
        "WHERE exposure_name LIKE 'r01043%'").fetchone() == (1043, "F146", 54.7, True, "PUBLIC")

    new = _files("r0104301001001001002_0001", "0104301001001001002", 268.5, -29.0,
                 made="2026-12-15T10:00:00.0000000")
    mast = _mast([*A, *B, *C, *new])
    read, note = roman.sync_exposures(empty_catalog, mast, run)
    # C is inside the three days read again; A and B are older and are not asked for
    assert (read, note) == (2, "files made since 2026-12-11T10:00:00")
    assert len(_names(empty_catalog)) == 4
    assert [a.get("count_only", False) for a in mast.session.asked] == [False, True]


@pytest.mark.db
def test_a_reprocessed_exposure_replaces_the_row_it_had(empty_catalog):
    run = _run(empty_catalog)
    raw_only = _files("r0108701001001001001_0001", "0108701001001001001", 290.0, 44.0, level="1")
    roman.sync_exposures(empty_catalog, _mast(raw_only), run)
    assert empty_catalog.execute("SELECT calibrated FROM roman_exposure").fetchone()[0] is False
    later = _files("r0108701001001001001_0001", "0108701001001001001", 290.0, 44.0,
                   made="2026-12-09T10:00:00.0000000")
    roman.sync_exposures(empty_catalog, _mast(later), run)
    assert empty_catalog.execute("SELECT calibrated, file_date FROM roman_exposure").fetchall() == [
        (True, dt.datetime(2026, 12, 9, 10, tzinfo=dt.UTC))]


@pytest.mark.db
def test_a_withdrawn_file_is_let_go_and_its_pointing_with_it(empty_catalog):
    run = _run(empty_catalog)
    roman.sync_exposures(empty_catalog, _mast([*A, *B, *C]), run)
    read, note = roman.sync_exposures(empty_catalog, _mast([*A, *B]), run)
    assert note == "whole list; 1 exposures no longer listed"
    assert read == 2
    assert len(_names(empty_catalog)) == 2
    assert empty_catalog.execute("SELECT count(*) FROM roman_pointing").fetchone()[0] == 1


@pytest.mark.db
def test_a_short_read_is_not_taken_for_withdrawn_files(empty_catalog, monkeypatch):
    run = _run(empty_catalog)
    roman.sync_exposures(empty_catalog, _mast([*A, *B, *C]), run)
    mast = _mast([*A, *B])  # two rows are read back ...
    monkeypatch.setattr(mast, "count", lambda conditions: 4)  # ... of four MAST says it has
    _read, note = roman.sync_exposures(empty_catalog, mast, run)
    assert note == "whole list; read 2 of 4, so nothing was dropped"
    assert len(_names(empty_catalog)) == 3


@pytest.mark.db
def test_the_pull_is_ledgered_and_not_repeated_within_the_day(empty_catalog, stand_in):
    stand_in([*A, *C])
    assert roman.run_roman_exposures(empty_catalog) == 2
    assert roman.run_roman_exposures(empty_catalog) == 0
    assert empty_catalog.execute(
        "SELECT status, rows_ingested, bytes_downloaded, notes FROM ingest_run "
        "WHERE source = 'mast' AND endpoint = 'roman_exposures' ORDER BY ingest_run_id"
    ).fetchall() == [("ok", 2, 200, "whole list"), ("skipped_fresh", 0, 0, None)]


@pytest.mark.db
def test_a_pull_that_fails_lands_nothing_and_says_why(empty_catalog, monkeypatch, stand_in):
    # the first page is good, the second is an error page: half a list must not be kept
    monkeypatch.setattr(roman, "PAGE", 1)
    stand_in([], [_Answer({"totalResults": 2}),
                  _Answer({"results": [{c: A[0][c] for c in roman._EXPOSURE_COLS}]}),
                  _Answer({"message": "maintenance"})])
    with pytest.raises(roman.RomanSearchError):
        roman.run_roman_exposures(empty_catalog)
    assert _names(empty_catalog) == set()
    status, notes = empty_catalog.execute(
        "SELECT status, notes FROM ingest_run WHERE source = 'mast' "
        "AND endpoint = 'roman_exposures'").fetchone()
    assert status == "error" and "no results in MAST's answer" in notes


# ---- outlines --------------------------------------------------------------------------------


def _catalogue(conn, *positions):
    run = _run(conn)
    for ra, dec in positions:
        conn.execute("INSERT INTO raw_ps (pl_name, ra_deg, dec_deg, ingest_run_id) "
                     "VALUES ('x b', %s, %s, %s)", (ra, dec, run))


def _outlined(conn) -> dict[str, list[int]]:
    return {
        name: detectors for name, detectors in conn.execute(
            "SELECT p.exemplar, array_agg(f.detector ORDER BY f.detector) FROM roman_pointing p "
            "JOIN roman_footprint f USING (pointing_id) GROUP BY p.exemplar")
    }


@pytest.mark.db
def test_outlines_are_read_once_per_pointing_and_only_near_a_catalogued_star(empty_catalog):
    roman.sync_exposures(empty_catalog, _mast([*A, *B, *C]), _run(empty_catalog))
    _catalogue(empty_catalog, (290.3, 44.1))  # near A and B's shared pointing, nowhere near C
    due = roman.outlines_due(empty_catalog, roman.catalogued_positions(empty_catalog))
    assert [d["exemplar"] for d in due] == ["r0108701001001001001_0001"]

    mast = _mast([*A, *B, *C])
    assert roman.fetch_outlines(empty_catalog, mast, due) == 1
    assert _outlined(empty_catalog) == {"r0108701001001001001_0001": [1, 2]}
    assert empty_catalog.execute("SELECT corners FROM roman_footprint WHERE detector = 1"
                            ).fetchone()[0] == pytest.approx(
        [289.94, 43.94, 290.06, 43.94, 290.06, 44.06, 289.94, 44.06])
    # done is done: nothing is due, so the nightly makes no request and no ledger row
    assert roman.outlines_due(empty_catalog, roman.catalogued_positions(empty_catalog)) == []


@pytest.mark.db
def test_a_star_added_later_makes_its_pointing_due(empty_catalog):
    roman.sync_exposures(empty_catalog, _mast([*A, *C]), _run(empty_catalog))
    no_stars = roman.catalogued_positions(empty_catalog)
    assert roman.outlines_due(empty_catalog, no_stars) == []
    _catalogue(empty_catalog, (268.1, -29.1))
    due = roman.outlines_due(empty_catalog, roman.catalogued_positions(empty_catalog))
    assert [d["exemplar"] for d in due] == ["r0104301001001001001_0001"]


@pytest.mark.db
def test_a_reprocessed_exposure_has_its_outline_read_again(empty_catalog):
    run = _run(empty_catalog)
    _catalogue(empty_catalog, (290.0, 44.0))
    stars = roman.catalogued_positions(empty_catalog)
    roman.sync_exposures(empty_catalog, _mast(A), run)
    roman.fetch_outlines(empty_catalog, _mast(A), roman.outlines_due(empty_catalog, stars))

    moved = _files("r0108701001001001001_0001", "0108701001001001001", 290.0, 44.0,
                   made="2026-12-10T10:00:00.0000000")
    for f in moved:
        f["s_region"] = _outline(290.5, 44.0)
    roman.sync_exposures(empty_catalog, _mast(moved), run)
    due = roman.outlines_due(empty_catalog, stars)
    assert len(due) == 1
    roman.fetch_outlines(empty_catalog, _mast(moved), due)
    corners = empty_catalog.execute("SELECT corners[1] FROM roman_footprint ORDER BY detector")
    assert [c for (c,) in corners] == pytest.approx([290.44, 290.44])
    assert roman.outlines_due(empty_catalog, stars) == []


@pytest.mark.db
@pytest.mark.parametrize("over", [{"level": "1"}, {"access": "RESTRICTED"}])
def test_an_exposure_nobody_can_use_is_not_outlined(empty_catalog, over):
    files = _files("r0108701001001001001_0001", "0108701001001001001", 290.0, 44.0, **over)
    _catalogue(empty_catalog, (290.0, 44.0))
    roman.sync_exposures(empty_catalog, _mast(files), _run(empty_catalog))
    assert roman.outlines_due(empty_catalog, roman.catalogued_positions(empty_catalog)) == []


@pytest.mark.db
def test_a_backfill_works_through_the_visits_and_keeps_what_it_has(empty_catalog, monkeypatch):
    """Sixty visits a request in life, one here. The second visit's request fails: the first
    visit's outlines stay, and only the rest is due the next night."""
    monkeypatch.setattr(roman, "VISITS_PER_REQUEST", 1)
    roman.sync_exposures(empty_catalog, _mast([*A, *C]), _run(empty_catalog))
    _catalogue(empty_catalog, (290.0, 44.0), (268.0, -29.0))
    stars = roman.catalogued_positions(empty_catalog)
    due = roman.outlines_due(empty_catalog, stars)
    assert len(due) == 2

    mast = _mast([*A, *C])
    asked_once = mast.session.post

    def then_down(*args, **kwargs):
        if len(mast.session.asked) >= 1:
            mast.session.failures = [_Answer({}, 503)]
        return asked_once(*args, **kwargs)

    monkeypatch.setattr(mast.session, "post", then_down)
    with pytest.raises(requests.HTTPError):
        roman.fetch_outlines(empty_catalog, mast, due)
    empty_catalog.rollback()
    assert _outlined(empty_catalog) == {"r0104301001001001001_0001": [1, 2]}
    left = roman.outlines_due(empty_catalog, stars)
    assert [d["exemplar"] for d in left] == ["r0108701001001001001_0001"]


@pytest.mark.db
def test_an_exposure_mast_gives_no_outline_for_stays_due(empty_catalog, caplog):
    roman.sync_exposures(empty_catalog, _mast(A), _run(empty_catalog))
    _catalogue(empty_catalog, (290.0, 44.0))
    due = roman.outlines_due(empty_catalog, roman.catalogued_positions(empty_catalog))
    blank = [{**f, "s_region": None} for f in A]
    with caplog.at_level("WARNING", logger="ingest.roman"):
        assert roman.fetch_outlines(empty_catalog, _mast(blank), due) == 0
    assert "MAST listed no outlines for 1 of 1 exposures" in caplog.text
    assert len(roman.outlines_due(empty_catalog, roman.catalogued_positions(empty_catalog))) == 1


@pytest.mark.db
def test_the_outline_pull_opens_a_ledger_row_only_when_there_is_work(empty_catalog, stand_in):
    mast = stand_in(A)
    ledger = ("SELECT status, rows_ingested, notes FROM ingest_run "
              "WHERE source = 'mast' AND endpoint = 'roman_footprints'")
    assert roman.run_roman_footprints(empty_catalog) == 0
    assert empty_catalog.execute(ledger).fetchall() == []
    roman.sync_exposures(empty_catalog, mast, _run(empty_catalog))
    _catalogue(empty_catalog, (290.0, 44.0))
    assert roman.run_roman_footprints(empty_catalog) == 1
    assert roman.run_roman_footprints(empty_catalog) == 0
    assert empty_catalog.execute(ledger).fetchall() == [("ok", 1, "outlines of 1 of 1 pointings")]


def test_the_two_roman_pulls_run_after_the_catalogs_they_read():
    from ingest import loaders

    assert loaders.ALL_LOADERS[-2:] == [roman.run_roman_exposures, roman.run_roman_footprints]


def test_the_loader_asks_as_the_project_does_and_names_nobody():
    """The User-Agent every pull carries: the project's name, no person and no address."""
    assert re.fullmatch(r"[\w./ ()+:;-]+", runlog.USER_AGENT)
    assert "@" not in runlog.USER_AGENT
