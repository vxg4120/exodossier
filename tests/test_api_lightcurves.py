"""The light-curve results endpoints (/api/lightcurves/*): grading, summary shape, pagination,
the 400/404 paths and the empty state; and the recovery report, which grades with the same rules.

``grade`` is pure and tested on plain dicts. The endpoint tests plant a small slice (one target per
outcome) inside a transaction that is rolled back at teardown, after emptying the Wave 2 tables in
that same transaction, so they run the same on a database with a real run and on one without.
The API's get_db dependency is pointed at that transaction for the duration of a test.

The rebuild test runs identity/build.py's own reset (every row of the derived graph deleted, the
ids counted from 1 again) inside that transaction and checks that the results survive it and
re-resolve to the re-inserted candidate's new id.
"""

import json
import re
import warnings
from datetime import date, datetime
from pathlib import Path

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.rows import dict_row, tuple_row  # noqa: E402

from api.deps import get_db  # noqa: E402
from api.main import app  # noqa: E402
from api.routers import lightcurves  # noqa: E402
from api.routers.lightcurves import COHORTS, VERDICTS, grade  # noqa: E402
from quality.recovery_report import SNR_MIN, generate_report, match_period  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")
ROOT = Path(__file__).resolve().parents[1]

BTJD = 2457000.0
OK = {"status": "ok", "notes": None}


def _t(cohort="gold_planet", period=10.0, epoch=BTJD + 1000.0, depth=2000.0):
    return {"cohort": cohort, "known_period_days": period, "known_epoch_bjd": epoch,
            "known_depth_ppm": depth}


def _d(method="bls", period=10.0, snr=50.0, epoch=1000.0):
    return {"method": method, "period_days": period, "epoch_bjd": epoch, "depth_ppm": 2000.0,
            "duration_hr": 3.0, "snr": snr, "sde": None, "rank": 1}


# ---- pure grading ------------------------------------------------------------------------------

def test_grade_pending_and_failed_runs():
    assert grade(_t(), None, [])["verdict"] == "pending"
    assert grade(_t(), {"status": "running", "notes": None}, [])["verdict"] == "running"
    g = grade(_t(), {"status": "timeout", "notes": "TLS over 150 s"}, [])
    assert g["verdict"] == "not_processed"
    assert "timeout" in g["reason"] and "150 s" in g["reason"]


def test_grade_gold_planet_exact_harmonic_and_miss():
    g = grade(_t(), OK, [_d(period=10.02)])
    assert g["verdict"] == "recovered" and g["match"] == 1.0
    assert g["best"]["method"] == "bls" and g["phase_offset"] == pytest.approx(0.0)

    g = grade(_t(), OK, [_d(period=20.0)])
    assert g["verdict"] == "recovered_harmonic" and g["match"] == 2.0

    # the right period below SNR 7 is not a recovery
    g = grade(_t(), OK, [_d(period=10.0, snr=5.0)])
    assert g["verdict"] == "missed" and g["reason"]

    # beyond the 50-day periodic cap: the documented blind spot is the reason given
    g = grade(_t(period=260.0), OK, [_d(period=40.0)])
    assert g["verdict"] == "missed" and "50 d" in g["reason"]


def test_a_miss_says_what_the_search_found():
    """HR 858 d: the search locked onto the inner planet b, at SNR 26.5. The note used to read
    "shallow (209 ppm); best BLS/TLS SNR=26.5 < 7"."""
    d, found = _t(period=11.2305, depth=209.0), [_d(period=3.58486, snr=26.5)]
    others = [("HR 858 b", 3.585287), ("HR 858 c", 5.973865)]
    assert grade(d, OK, found, others)["reason"] == (
        "strongest signal (SNR 26.5) is at 3.585 d, the period of HR 858 b")
    # a neighbour more than 1% away is not named; of two that are close enough, the closer one is
    for neighbours in ((), [("HR 858 c", 5.973865)], [("HR 858 b", 3.54)]):
        assert grade(d, OK, found, neighbours)["reason"] == (
            "strongest signal (SNR 26.5) is at 3.585 d, not at the catalog period")
    two = [("a farther one", 3.60), ("the closer one", 3.585)]
    assert grade(d, OK, found, two)["reason"].endswith("the period of the closer one")


@pytest.mark.parametrize("depth", [209.0, 2000.0, None])
def test_a_note_never_calls_a_strong_signal_weak(depth):
    for tenths in range(0, 300):
        snr = tenths / 10 + 0.06  # 6.96 reads 7.0 when rounded
        reason = grade(_t(depth=depth), OK, [_d(period=3.7, snr=snr)])["reason"]
        weak = re.search(r"SNR=([\d.]+) < 7|above SNR 7 \(best=([\d.]+)\)", reason)
        assert (weak is None) is (snr >= SNR_MIN), reason
        if weak:
            assert float(weak[1] or weak[2]) < SNR_MIN, reason
        else:
            assert f"SNR {snr:.1f}" in reason and "3.700 d" in reason
    assert grade(_t(depth=depth), OK, [])["reason"]


def test_grade_false_positive_and_discovery():
    fp = _t(cohort="gold_fp")
    assert grade(fp, OK, [_d(period=10.0)])["verdict"] == "signal_at_catalog_period"
    assert grade(fp, OK, [_d(period=13.7)])["verdict"] == "signal"
    assert grade(fp, OK, [_d(period=13.7, snr=3.0)])["verdict"] == "no_signal"
    # TOI 4314.01: a signal at half the catalog period is not at the catalog period
    half = grade(_t(cohort="gold_fp", period=73.58), OK, [_d(period=37.0, snr=24.8)])
    assert (half["verdict"], half["match"]) == ("signal_at_harmonic", 0.5)
    # and noise is no signal, whatever period it peaks at
    weak = grade(fp, OK, [_d(period=10.0, snr=4.0)])
    assert (weak["verdict"], weak["match"]) == ("no_signal", None)
    assert grade(fp, OK, [])["verdict"] == "no_signal"

    disc = _t(cohort="discovery", period=None)
    se = _d(method="single_event", period=None, snr=30.0)
    g = grade(disc, OK, [_d(period=33.0, snr=4.0), se])
    assert g["verdict"] == "signal" and g["single_event"]["snr"] == 30.0
    assert grade(disc, OK, [_d(period=33.0, snr=4.0)])["verdict"] == "below_threshold"


# ---- endpoints over a planted slice ------------------------------------------------------------

def _wipe(cur):
    for table in ("detection", "fp_scenario", "pipeline_run", "target"):
        cur.execute(f"DELETE FROM {table}")


def _toi_link(cur, cand, toi):
    """The crosswalk row identity/build.py writes for a TOI (exofop and nea each assert one)."""
    for source in ("exofop", "nea"):
        cur.execute("INSERT INTO entity_identifier (candidate_id, id_type, id_value, source) "
                    "VALUES (%s, 'toi', %s, %s)", (cand, toi, source))


def _plant(cur, n, cohort, toi, period, dets, status="ok"):
    tic = 990100000 + n
    cur.execute("INSERT INTO star (tic_id, canonical_name) VALUES (%s, %s) RETURNING star_id",
                (tic, f"LC-TEST-{n}"))
    star = cur.fetchone()["star_id"]
    cur.execute("INSERT INTO candidate (star_id, canonical_name) VALUES (%s, %s) "
                "RETURNING candidate_id", (star, f"LC-TEST-{n} b"))
    cand = cur.fetchone()["candidate_id"]
    _toi_link(cur, cand, toi)
    cur.execute(
        """INSERT INTO target (candidate_id, tic_id, toi, cohort, stratum, tfopwg_disp,
               known_period_days, known_epoch_bjd, known_depth_ppm, select_rule)
           VALUES (%s,%s,%s,%s,'test','CP',%s,%s,2000,'test') RETURNING target_id""",
        (cand, tic, toi, cohort, period, BTJD + 1000.0),
    )
    target = cur.fetchone()["target_id"]
    if status is None:
        return cand
    cur.execute(
        """INSERT INTO pipeline_run (target_id, tic_id, status, runtime_s, data_vintage,
               finished_at) VALUES (%s,%s,%s,42,'2026-07-15','2026-07-15 21:30+00')
           RETURNING pipeline_run_id""",
        (target, tic, status),
    )
    run = cur.fetchone()["pipeline_run_id"]
    for d in dets:
        cur.execute(
            """INSERT INTO detection (pipeline_run_id, tic_id, method, rank, period_days,
                   epoch_bjd, depth_ppm, duration_hr, snr) VALUES (%s,%s,%s,1,%s,%s,2000,3,%s)""",
            (run, tic, d["method"], d["period_days"], d["epoch_bjd"], d["snr"]),
        )
    return cand


@pytest.fixture
def lc_db(db_conn):
    db_conn.row_factory = dict_row
    with db_conn.cursor() as cur:
        _wipe(cur)

    def _override():
        yield db_conn

    app.dependency_overrides[get_db] = _override
    try:
        yield db_conn
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def planted(lc_db):
    with lc_db.cursor() as cur:
        ids = {
            "hit": _plant(cur, 1, "gold_planet", "9001.01", 10.0, [_d(period=10.01, snr=80.0)]),
            "miss": _plant(cur, 2, "gold_planet", "9002.01", 260.0, [_d(period=40.0)]),
            "fp": _plant(cur, 3, "gold_fp", "9003.01", 5.0, [_d(period=5.0, snr=300.0)]),
            "disc": _plant(cur, 4, "discovery", "9004.01", None,
                           [_d(period=33.0, snr=4.0),
                            _d(method="single_event", period=None, snr=25.0)]),
            "error": _plant(cur, 5, "discovery", "9005.01", 40.0, [], status="error"),
            "pending": _plant(cur, 6, "discovery", "9006.01", 45.0, [], status=None),
        }
    return ids


client = TestClient(app)


@pytest.mark.db
def test_summary_shape_and_counts(planted):
    s = client.get("/api/lightcurves/summary").json()
    assert s["state"] == "ready"
    assert (s["targets"], s["processed"], s["not_processed"], s["pending"]) == (6, 4, 1, 1)
    assert s["gold_planets"] == {"targets": 2, "recovered": 1, "recovered_exact": 1}
    assert s["gold_false_positives"] == {"targets": 1, "with_signal": 1}
    assert s["discovery"] == {"targets": 3, "with_signal": 1}
    assert set(s["by_cohort"]) == {"gold_planet", "gold_fp", "discovery"}
    assert s["by_cohort"]["gold_planet"]["by_verdict"] == {"recovered": 1, "missed": 1}
    assert s["last_run_at"].startswith("2026-07-15")
    assert s["data_vintage"] == "2026-07-15"
    assert s["rules"]["snr_min"] == 7.0
    for key in ("lightcurve_files", "lightcurve_stars", "last_fetch_at", "median_runtime_s"):
        assert key in s


@pytest.mark.db
def test_the_false_positive_group_is_counted_by_what_was_found(lc_db):
    found = {"9101.01": 5.0, "9102.01": 2.5, "9103.01": 15.0, "9104.01": 8.1}
    with lc_db.cursor() as cur:
        for n, (toi, period) in enumerate(found.items(), start=20):
            _plant(cur, n, "gold_fp", toi, 5.0, [_d(period=period, snr=60.0)])
        _plant(cur, 30, "gold_fp", "9105.01", 5.0, [_d(period=5.0, snr=4.0)])
    s = client.get("/api/lightcurves/summary").json()
    assert s["by_cohort"]["gold_fp"]["by_verdict"] == {
        "signal_at_catalog_period": 1, "signal_at_harmonic": 2, "signal": 1, "no_signal": 1}
    # every group with a signal counts as one: a harmonic does not fall out of the total
    assert s["gold_false_positives"] == {"targets": 5, "with_signal": 4}
    assert set(s["by_cohort"]["gold_fp"]["by_verdict"]) <= set(s["verdicts"])


@pytest.mark.db
def test_a_stored_period_of_zero_is_an_unknown_period(planted, lc_db):
    """ExoFOP writes 0 where only one transit was seen. As a number it read "0" in the period
    column and sorted before every real period."""
    with lc_db.cursor() as cur:
        zero = _plant(cur, 40, "discovery", "9201.01", 0, [_d(period=43.6, snr=22.5)])
    rows = client.get("/api/lightcurves/results", params={"sort": "period"}).json()["rows"]
    by_toi = {r["toi"]: r for r in rows}
    assert by_toi["9201.01"]["known_period_days"] is None
    assert by_toi["9201.01"]["verdict"] == "signal"
    assert {r["toi"] for r in rows[-2:]} == {"9201.01", "9004.01"}  # the two without a period
    one = client.get(f"/api/lightcurves/target/{zero}").json()
    assert one["known_period_days"] is None


@pytest.mark.db
def test_the_page_and_the_report_name_the_neighbour_the_search_found(lc_db):
    """HD 136352 b was missed because the strongest signal is its sibling, planet c. Both places
    that explain a miss take the name from the graph."""
    with lc_db.cursor() as cur:
        b = _plant(cur, 50, "gold_planet", "9301.01", 11.578, [_d(period=27.5917, snr=30.8)])
        _plant(cur, 51, "gold_fp", "9302.01", 73.58, [_d(period=37.0, snr=24.8)])
        _plant(cur, 52, "gold_fp", "9303.01", 5.0, [_d(period=5.0, snr=6.96)])
        cur.execute("SELECT star_id FROM candidate WHERE candidate_id = %s", (b,))
        star = cur.fetchone()["star_id"]
        cur.executemany(
            "INSERT INTO candidate (star_id, canonical_name, period_days) VALUES (%s, %s, %s)",
            [(star, "LC-TEST-50 c", 27.59221), (star, "LC-TEST-50 d", 107.245),
             (star, "LC-TEST-50 e", None)])
        # the planet itself, at the period another source gives it, is no neighbour of its own
        cur.execute("UPDATE candidate SET period_days = 27.5917 WHERE candidate_id = %s", (b,))
    note = "strongest signal (SNR 30.8) is at 27.592 d, the period of LC-TEST-50 c"
    assert client.get(f"/api/lightcurves/target/{b}").json()["reason"] == note
    lc_db.row_factory = tuple_row
    report = generate_report(lc_db)
    assert f"| 9301.01 | CP | 11.578 | MISS | - | - | - | {note} |" in report
    assert "| 9302.01 | CP | 73.580 | 37.000 | 24.8 | signal@harmonic x0.5 |" in report
    assert "| 9303.01 | CP | 5.000 | 5.000 | 6.9 | no signal |" in report  # not "7.0"
    assert "transit-like signal in 1/2" in report


@pytest.mark.db
def test_results_pagination_sort_and_links(planted):
    r = client.get("/api/lightcurves/results", params={"limit": 4, "offset": 0}).json()
    assert r["total"] == 6 and len(r["rows"]) == 4
    # cohort order: gold planets, then false positives, then discovery
    assert [row["cohort"] for row in r["rows"]] == ["gold_planet", "gold_planet", "gold_fp",
                                                    "discovery"]
    rest = client.get("/api/lightcurves/results", params={"limit": 4, "offset": 4}).json()
    assert len(rest["rows"]) == 2
    seen = {row["candidate_id"] for row in r["rows"] + rest["rows"]}
    assert seen == set(planted.values())

    first = r["rows"][0]
    assert first["toi"] == "9001.01" and first["verdict"] == "recovered"
    assert first["name"] == "LC-TEST-1 b" and first["tic_id"] == "990100001"
    # the row links to its planet by an address that the rebuild does not change
    assert first["preferred_id"] == "LC-TEST-1 b"
    linked = client.get(f"/api/target/{first['preferred_id']}").json()
    assert linked["candidate"]["candidate_id"] == first["candidate_id"]

    by_snr = client.get("/api/lightcurves/results", params={"sort": "snr"}).json()["rows"]
    assert by_snr[0]["candidate_id"] == planted["fp"]
    only = client.get("/api/lightcurves/results", params={"cohort": "discovery"}).json()
    assert only["total"] == 3 and {row["cohort"] for row in only["rows"]} == {"discovery"}


@pytest.mark.db
def test_bad_params_and_404(planted):
    # one status for bad input, as the Literal-validated sort and limit already answered
    assert client.get("/api/lightcurves/results", params={"cohort": "nope"}).status_code == 422
    assert client.get("/api/lightcurves/results", params={"sort": "nope"}).status_code == 422
    assert client.get("/api/lightcurves/results", params={"limit": 0}).status_code == 422
    one = client.get(f"/api/lightcurves/target/{planted['miss']}")
    assert one.status_code == 200 and one.json()["verdict"] == "missed"
    assert client.get("/api/lightcurves/target/-1").status_code == 404


@pytest.mark.db
def test_rows_carry_todays_tfopwg_disposition_beside_the_answer_key(planted, lc_db):
    """The stored answer key never changes after selection, so a TOI that TFOPWG has confirmed
    since reads as the old label; the row also carries today's exofop_toi claim, and the grade
    still reads the answer key."""
    with lc_db.cursor() as cur:
        cur.execute("INSERT INTO ingest_run (source, endpoint, started_at, status) "
                    "VALUES ('exofop', 'toi_csv', now(), 'ok') RETURNING ingest_run_id")
        run = cur.fetchone()["ingest_run_id"]
        cur.execute(
            "INSERT INTO source_assertion (candidate_id, source_key, attribute, value, source, "
            "observed_at, ingest_run_id) VALUES (%s, '9001.01', 'disposition', 'FP', "
            "'exofop_toi', now(), %s)",
            (planted["hit"], run),
        )
    rows = {r["toi"]: r for r in client.get("/api/lightcurves/results",
                                            params={"limit": 50}).json()["rows"]}
    assert (rows["9001.01"]["tfopwg_disp"], rows["9001.01"]["tfopwg_disp_now"]) == ("CP", "FP")
    assert rows["9001.01"]["verdict"] == "recovered"  # graded against the answer key
    assert rows["9002.01"]["tfopwg_disp_now"] is None  # no exofop_toi claim in the graph


def test_discovery_description_dates_the_answer_key():
    """The discovery slice was drawn from ExoFOP's July 15, 2026 list; it does not claim its TOIs
    are planet candidates today."""
    desc = COHORTS["discovery"]["description"]
    assert "July 15, 2026" in desc
    assert not desc.startswith("Long-period (P ≥ 30 d) and single-transit planet candidates")


@pytest.mark.db
def test_empty_state(lc_db):
    """No targets (what every graph rebuild leaves behind): zero counts, not an error."""
    s = client.get("/api/lightcurves/summary").json()
    assert s["state"] == "empty"
    assert (s["targets"], s["processed"], s["gold_planets"]["recovered"]) == (0, 0, 0)
    assert s["last_run_at"] is None
    r = client.get("/api/lightcurves/results").json()
    assert r["rows"] == [] and r["total"] == 0


def test_build_truncate_list_spares_the_result_tables():
    """The rebuild empties only the derived graph, never a Wave 2 table."""
    from identity.build import _DERIVED_TABLES

    named = {t.strip() for t in _DERIVED_TABLES.split(",")}
    assert named.isdisjoint({"target", "pipeline_run", "detection", "fp_scenario",
                             "lightcurve_file"})


@pytest.mark.db
def test_results_survive_the_graph_rebuild(planted, lc_db):
    """The nightly rebuild empties the graph and renumbers candidates. The results must survive
    it, and once the planet is back under a NEW candidate_id the row links there."""
    from identity.build import _reset

    before = client.get("/api/lightcurves/results", params={"limit": 200}).json()
    old_id = planted["hit"]
    assert any(r["candidate_id"] == old_id for r in before["rows"])

    with lc_db.cursor() as cur:
        cur.execute("SELECT max(candidate_id) AS m FROM candidate")
        high = cur.fetchone()["m"]
    _reset(lc_db)  # exactly what the build does first

    # The graph is gone, the results are not; with no crosswalk nothing links.
    s = client.get("/api/lightcurves/summary").json()
    assert (s["targets"], s["processed"]) == (6, 4)
    assert s["gold_planets"]["recovered"] == 1
    gone = client.get("/api/lightcurves/results", params={"limit": 200}).json()["rows"]
    assert len(gone) == 6 and all(r["candidate_id"] is None for r in gone)
    assert {r["name"] for r in gone} >= {"TOI-9001.01"}  # renders without a link

    # The rebuild re-inserts the planet; push the identity past the old ids so it gets a new one.
    with lc_db.cursor() as cur:
        cur.execute("SELECT setval(pg_get_serial_sequence('candidate', 'candidate_id'), %s)",
                    (high + 1000,))
        cur.execute("INSERT INTO star (tic_id, canonical_name) VALUES (990100001, 'LC-TEST-1') "
                    "RETURNING star_id")
        star = cur.fetchone()["star_id"]
        cur.execute("INSERT INTO candidate (star_id, canonical_name) VALUES (%s, 'LC-TEST-1 b') "
                    "RETURNING candidate_id", (star,))
        new_id = cur.fetchone()["candidate_id"]
        _toi_link(cur, new_id, "9001.01")
    assert new_id != old_id

    row = next(r for r in client.get("/api/lightcurves/results", params={"limit": 200}).json()
               ["rows"] if r["toi"] == "9001.01")
    assert row["candidate_id"] == new_id and row["name"] == "LC-TEST-1 b"
    assert row["verdict"] == "recovered"
    assert client.get(f"/api/lightcurves/target/{new_id}").json()["toi"] == "9001.01"
    assert client.get(f"/api/target/{new_id}").status_code == 200
    # the other five still have no candidate in the rebuilt graph and stay unlinked
    others = [r for r in client.get("/api/lightcurves/results", params={"limit": 200}).json()
              ["rows"] if r["toi"] != "9001.01"]
    assert all(r["candidate_id"] is None for r in others)


@pytest.mark.db
def test_deleting_a_target_takes_its_runs(planted, lc_db):
    """select_targets.persist() deletes targets the catalogs no longer select; their runs,
    detections and FP scenarios go with them (ON DELETE CASCADE, migration 0007)."""
    with lc_db.cursor() as cur:
        cur.execute("SELECT target_id FROM target WHERE toi = '9001.01'")
        tid = cur.fetchone()["target_id"]
        cur.execute("INSERT INTO fp_scenario (target_id, tic_id, scenario, probability) "
                    "SELECT target_id, tic_id, 'FPP', 0.1 FROM target WHERE target_id = %s",
                    (tid,))
        cur.execute("DELETE FROM target WHERE toi <> ALL(%s)",
                    ([t for t in ("9002.01", "9003.01", "9004.01", "9005.01", "9006.01")],))
        cur.execute("""SELECT (SELECT count(*) FROM pipeline_run WHERE target_id = %(t)s) AS runs,
                              (SELECT count(*) FROM detection d JOIN pipeline_run r
                                   USING (pipeline_run_id) WHERE r.target_id = %(t)s) AS dets,
                              (SELECT count(*) FROM detection WHERE tic_id = 990100001) AS orphans,
                              (SELECT count(*) FROM fp_scenario WHERE target_id = %(t)s) AS fps""",
                    {"t": tid})
        assert cur.fetchone() == {"runs": 0, "dets": 0, "orphans": 0, "fps": 0}
    assert client.get("/api/lightcurves/summary").json()["targets"] == 5


# ---- the committed report and the offline data obey the same rules -----------------------------

def _tables(markdown):
    """Every row of the report's tables, as a list of cells."""
    rows = [[c.strip() for c in line.strip("| \n").split("|")]
            for line in markdown.splitlines() if line.startswith("|")]
    return [r for r in rows if not set(r[0]) <= {"-"}]


def test_the_committed_report_does_not_contradict_itself():
    """The run behind it is in the production database, so a row that a rule change touches is
    corrected by hand. Every row is held to its own numbers here."""
    rows = _tables((ROOT / "docs/reports/recovery_report.md").read_text())
    misses = [r[-1] for r in rows if "MISS" in r]
    false_positives = [r for r in rows if len(r) == 6 and r[1] in ("FP", "FA")]
    assert misses and false_positives
    for note in misses:
        for snr in re.findall(r"SNR=([\d.]+) < 7", note):
            assert float(snr) < SNR_MIN, note
    for toi, _, known, found, snr, label in false_positives:
        ratio = None if found == "-" else match_period(float(found), float(known))
        if found == "-" or float(snr) < SNR_MIN:
            assert label == "no signal", toi
        elif ratio is None:
            assert label == "signal", toi
        else:
            where = "catalog-P" if ratio == 1 else f"harmonic x{ratio:g}"
            assert label == f"signal@{where}", toi


class _Counts:
    """A connection for the summary's two counting queries, answered from the file's own summary."""

    def __init__(self, s):
        when = datetime.fromisoformat
        self.answers = iter([
            {"files": s["lightcurve_files"], "stars": s["lightcurve_stars"],
             "last_fetch": when(s["last_fetch_at"])},
            {"last_run": when(s["last_run_at"]), "vintage": date.fromisoformat(s["data_vintage"]),
             "attempts": s["run_attempts"]}])

    def cursor(self):
        return self

    __enter__ = cursor

    def __exit__(self, *exc):
        return False

    def execute(self, *query):
        pass

    def fetchone(self):
        return next(self.answers)


def test_the_offline_results_are_what_the_api_would_answer(monkeypatch):
    """web/src/api/fixtures/lightcurves.json, graded and counted again from its own numbers, for
    the planets of the offline dossiers its rows open."""
    fixtures = ROOT / "web/src/api/fixtures"
    mock = json.loads((fixtures / "lightcurves.json").read_text())
    dossiers = json.loads((fixtures / "targets.json").read_text())["targets"]
    rows = mock["rows"]
    for r in rows:
        dossier = dossiers[str(r["candidate_id"])]
        assert (r["name"], r["tic_id"]) == (dossier["candidate"]["name"], dossier["star"]["tic_id"])
        # the answer key is the TOI list's own period, not the one the planet's page shows: the
        # list gives TOI-2010 b 8 times the published period
        listed = [float(c["value"]) for a in dossier["attributes"] for c in a["assertions"]
                  if a["attribute"] == "period_days" and c["source"] == "exofop_toi"]
        period = listed[0] if r["toi"] else dossier["candidate"]["period_days"]
        assert r["known_period_days"] == (pytest.approx(period, rel=0.01) if period else None)
        run = {"status": r["run_status"], "notes": None} if r["run_status"] else None
        dets = [d | {"epoch_bjd": None} for d in (r["best"], r["single_event"]) if d]
        others = [(o["candidate"]["name"], o["candidate"]["period_days"]) for o in dossiers.values()
                  if o is not dossier and o["star"]["tic_id"] == r["tic_id"]
                  and o["candidate"]["period_days"]]
        g = grade(r | {"known_epoch_bjd": None}, run, dets, others)
        # the epochs are not in an answer, nor are the notes of a run that failed
        for key in {"verdict", "match", "best", "single_event", "reason"} - (
                {"reason"} if r["verdict"] == "not_processed" else set()):
            assert g[key] == r[key], (r["name"], key)
    monkeypatch.setattr(lightcurves, "_load", lambda db, cohort=None: rows)
    summary = lightcurves.lightcurve_summary(_Counts(mock["summary"]))
    assert json.loads(json.dumps(summary)) == mock["summary"]
    # one of each kind the page has words for
    assert {r["verdict"] for r in rows} == set(VERDICTS) - {"running"}
    assert any("the period of" in (r["reason"] or "") for r in rows)
    assert any(r["stratum"] == "single_transit" for r in rows)
    assert any(r["tfopwg_disp_now"] not in (None, r["tfopwg_disp"]) for r in rows)
