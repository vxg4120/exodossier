"""Loader parsing: typed projection, verbatim `extra`, the TIC-prefix quirk, and what is refused:
the archives answer some failures with status 200, and such an answer must not pass for a snapshot.
"""

import logging
import pathlib
import subprocess
import sys
from urllib.parse import parse_qs, urlparse

import pytest
import responses

from ingest import loaders

ROOT = pathlib.Path(__file__).resolve().parent.parent

_TOI_CSV = (
    "TIC ID,TOI,TFOPWG Disposition,Period (days),Planet Radius (R_Earth),Stellar Eff Temp (K)\n"
    "231663901,101.01,KP,1.4303699,13.187,5600\n"
    "12345,900.01,PC,,2.1,\n"
)

_PS_CSV = (
    "pl_name,hostname,tic_id,gaia_dr3_id,pl_orbper,pl_rade,pl_trandep\n"
    "Kepler-227 b,Kepler-227,TIC 158722002,Gaia DR3 123,9.488,2.26,0.05\n"
)


def test_parse_toi_typed_projection_and_extra():
    rows = loaders.parse_rows(_TOI_CSV, loaders._EXOFOP_TOI_COLS)
    assert len(rows) == 2
    r0 = rows[0]
    assert r0["tic_id"] == 231663901
    assert r0["toi"] == "101.01"
    assert r0["tfopwg_disposition"] == "KP"
    assert abs(r0["period_days"] - 1.4303699) < 1e-6
    assert r0["teff_k"] == 5600.0
    # The full raw row is preserved verbatim in extra.
    assert r0["extra"]["TIC ID"] == "231663901"
    # Empty typed cells coerce to None.
    assert rows[1]["period_days"] is None
    assert rows[1]["teff_k"] is None


def test_parse_ps_strips_tic_prefix():
    rows = loaders.parse_rows(_PS_CSV, loaders._PS_COLS)
    assert rows[0]["tic_id"] == 158722002        # "TIC 158722002" -> 158722002
    assert rows[0]["gaia_id"] == "Gaia DR3 123"
    assert rows[0]["pl_name"] == "Kepler-227 b"


def test_tic_coercion_direct():
    assert loaders._coerce("tic", "TIC 158722002") == 158722002
    assert loaders._coerce("tic", "158722002") == 158722002
    assert loaders._coerce("tic", "") is None
    assert loaders._coerce("tic", "not a tic") is None


def test_tap_error_payload_raises():
    with pytest.raises(ValueError, match="non-CSV error"):
        loaders.parse_rows("ERROR\nORA-00904: invalid identifier\n", loaders._PS_COLS)


COLMAPS = [loaders._EXOFOP_TOI_COLS, loaders._EXOFOP_CTOI_COLS, loaders._NEA_TOI_COLS,
           loaders._KOI_COLS, loaders._PS_COLS, loaders._PSCOMPPARS_COLS]
_HTML = """<!DOCTYPE html>
<html lang="en"><head><title>Scheduled maintenance</title></head>
<body><p>pl_name, toi, ctoi, kepid and the other tables are back at 10:00, Pacific time.</p>
</body></html>
"""


@pytest.mark.parametrize("answer", [
    _HTML, '{"error": "service unavailable", "table": "pl_name"}\n', "Bad Gateway", "", "\n"])
@pytest.mark.parametrize("colmap", COLMAPS)
def test_an_answer_without_the_tables_key_column_raises(answer, colmap):
    with pytest.raises(ValueError, match="no '.*' column"):
        loaders.parse_rows(answer, colmap)


@pytest.mark.parametrize("colmap", COLMAPS)
def test_a_header_alone_raises(colmap):
    header = ",".join(source for _, source, _ in colmap)
    with pytest.raises(ValueError, match="no rows"):
        loaders.parse_rows(f"{header}\n", colmap)


def test_a_table_cut_off_inside_its_last_row_raises():
    with pytest.raises(ValueError, match="ends inside row 2"):
        loaders.parse_rows(_TOI_CSV[:-5], loaders._EXOFOP_TOI_COLS)
    # one that only lacks the last line end is whole
    assert len(loaders.parse_rows(_TOI_CSV.rstrip("\n"), loaders._EXOFOP_TOI_COLS)) == 2


def _koi_csv(rows: int) -> str:
    return "kepid,kepoi_name\n" + "".join(f"{i},K{i:05d}.01\n" for i in range(1, rows + 1))


@pytest.mark.db
@responses.activate
def test_a_pull_far_shorter_than_the_last_is_refused_until_the_owner_accepts_it(
    empty_catalog, monkeypatch, caplog
):
    """A KOI table cut at 40% once passed for tonight's, and the rebuild dropped 4,941 stars."""
    conn = empty_catalog

    def pull(body):
        responses.replace(responses.GET, loaders.NEA_TAP_URL, body=body)
        return loaders.run_koi_cumulative(conn)

    def a_day_later():
        conn.execute("UPDATE ingest_run SET finished_at = finished_at - interval '1 day'")

    def last():
        return conn.execute(
            "SELECT r.status, r.rows_ingested, r.notes, (SELECT count(*) FROM raw_koi_cumulative "
            "WHERE ingest_run_id = r.ingest_run_id) FROM ingest_run r ORDER BY ingest_run_id DESC "
            "LIMIT 1").fetchone()

    responses.add(responses.GET, loaders.NEA_TAP_URL)
    assert pull(_koi_csv(100)) == 100  # with nothing to compare it with, a first pull is taken
    a_day_later()
    for body in (_koi_csv(89), _HTML):
        with pytest.raises(ValueError):
            pull(body)
        status, rows, notes, landed = last()
        assert (status, rows, landed) == ("error", 0, 0)
    assert "no 'kepid' column" in notes
    assert pull(_koi_csv(90)) == 90  # the next run asks again, and a tenth fewer is still a table
    a_day_later()
    # a run from before empty tables were refused: ledgered as ok, and nothing to compare with
    conn.execute("INSERT INTO ingest_run (source, endpoint, started_at, finished_at, status, "
                 "rows_ingested) VALUES ('nea', 'tap_cumulative', now() - interval '1 day', "
                 "now() - interval '1 day', 'ok', 0)")
    with pytest.raises(ValueError, match="40 rows, and 90 in the last good pull"):
        pull(_koi_csv(40))
    assert "EXO_ACCEPT_SHRINK=tap_cumulative" in last()[2]

    monkeypatch.setenv("EXO_ACCEPT_SHRINK", "tap_ps, tap_cumulative")
    assert pull(_koi_csv(40)) == 40
    assert "40 rows accepted in place of 90" in caplog.text
    monkeypatch.delenv("EXO_ACCEPT_SHRINK")
    a_day_later()
    assert pull(_koi_csv(41)) == 41  # once: the accepted table is what the next is compared with


@pytest.mark.db
@responses.activate
def test_a_landing_without_a_column_that_is_now_asked_for_is_not_fresh(empty_catalog, caplog):
    """A deploy between two nightlies. The first rebuild of the new version must not wait a day for
    what it reads: how a planet was found, and which numbers NASA calculated."""
    caplog.set_level(logging.INFO, logger="ingest.loaders")
    conn = empty_catalog
    asked = parse_qs(urlparse(loaders._tap_url("ps")).query)["query"][0]
    columns = asked.removeprefix("select ").removesuffix(" from ps").split(",")
    before = [c for c in columns if c not in ("discoverymethod", "pl_radelim")]

    def pull(header):
        row = ",".join("K2-1 b" if c == "pl_name" else "1" for c in header)
        responses.replace(responses.GET, loaders.NEA_TAP_URL, body=f"{','.join(header)}\n{row}\n")
        return loaders.run_ps(conn)

    responses.add(responses.GET, loaders.NEA_TAP_URL)
    assert pull(before) == 1  # what the last version landed this morning
    assert pull(columns) == 1
    assert "asked for again, the last landing has no discoverymethod, pl_radelim" in caplog.text
    assert pull(columns) == 0  # and from here on once a day, as ever
    assert len(responses.calls) == 2
    assert [r[0] for r in conn.execute(
        "SELECT status FROM ingest_run WHERE endpoint = 'tap_ps' ORDER BY ingest_run_id")] == [
            "ok", "ok", "skipped_fresh"]


_NIGHT = """
import runpy, sys
from unittest.mock import MagicMock
import common.db
from ingest import loaders

def first(conn):
    return 7

def broken(conn):
    raise OSError("connection refused")

def last(conn):
    return 0  # skipped as fresh, which is not a failure

common.db.get_conn = MagicMock
loaders.ALL_LOADERS = [globals()[name] for name in sys.argv[1:]]
runpy.run_path("scripts/ingest_all.py", run_name="__main__")
"""


def test_a_feed_that_fails_does_not_stop_the_others_and_fails_the_step():
    """The nightly on the server tells the owner about a step only when it exits non-zero, so this
    runs the script as the nightly does, with other feeds in the place of the real ones."""
    def night(*feeds):
        return subprocess.run([sys.executable, "-c", _NIGHT, *feeds], cwd=ROOT, timeout=60,
                              capture_output=True, text=True)

    ended = night("first", "broken", "last")
    assert "first: 7\nbroken: ERROR: connection refused\nlast: 0\n" in ended.stdout
    assert ended.returncode == 1
    assert night("first", "last").returncode == 0


_TOI_SEXAGESIMAL_CSV = (
    "TIC ID,TOI,RA,Dec\n"
    "231663901,101.01,21:14:56.88,-55:52:18.71\n"
    "12345,900.01,05:48:33.56,+12:01:02.3\n"
    "67890,901.01,,\n"
)


def test_unparseable_cells_log_once_per_column_not_once_per_cell(caplog):
    """The TOI list ships RA/Dec as sexagesimal strings, which stay NULL by design (a TOI joins
    its star by TIC). One warning per cell wrote 16,296 lines into every nightly log, so its
    10 MB rotation kept only about ten days of the nightly's failure record."""
    with caplog.at_level("WARNING", logger="ingest.loaders"):
        rows = loaders.parse_rows(_TOI_SEXAGESIMAL_CSV, loaders._EXOFOP_TOI_COLS)
    assert [(r["ra_deg"], r["dec_deg"]) for r in rows] == [(None, None)] * 3
    warnings = [r.getMessage() for r in caplog.records]
    assert warnings == [
        "dropping 2 unparseable num cells in RA -> NULL (e.g. '21:14:56.88')",
        "dropping 2 unparseable num cells in Dec -> NULL (e.g. '-55:52:18.71')",
    ]


def test_koi_epoch_is_converted_from_bkjd_to_bjd():
    """The KOI table gives koi_time0bk in BKJD (BJD - 2454833.0). Loaded raw, Kepler-1999 b's
    epoch read 136.58 next to PS's 2454969.58 under the same BJD label."""
    assert loaders._coerce("bkjd", "136.5829") == pytest.approx(2454969.5829, rel=0, abs=1e-8)
    assert loaders._coerce("bkjd", "") is None
    assert loaders._coerce("bkjd", "n/a") is None
    koi_epoch = [kind for typed, src, kind in loaders._KOI_COLS if typed == "epoch_bjd"]
    assert koi_epoch == ["bkjd"]
