"""The Nancy Grace Roman Space Telescope's public imaging, from MAST's search service.

Roman launched on 2026-08-30. Its data are public as soon as MAST has processed them, with no
exclusive period, and MAST (the Mikulski Archive for Space Telescopes) lists every file it holds.
Two pulls turn that list into something the graph can use:

  * ``run_roman_exposures`` keeps one row per Wide Field Instrument imaging exposure, by reading
    the list for one of its 18 detectors (WFI01). The first run reads the whole list; every run
    after it asks only for files made since the last one, then checks its count against MAST's own
    and reads the whole list again when they differ.
  * ``run_roman_footprints`` reads where the 18 detectors fell on the sky, from the outline MAST
    publishes for each, but only for pointings with a catalogued star in reach. Exposures repeated
    at one pointing on one day share an outline.

Outlines are read and not computed from the pointing. The published detector layout moved several
times during commissioning (by up to 20 arcsec), so a fixed focal-plane model puts stars near a
detector's edge on the wrong side of it.

identity/roman.py joins the outlines to the catalogued stars at the end of every graph rebuild.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
from collections.abc import Iterator

import numpy as np
import requests

from ingest import runlog

logger = logging.getLogger(__name__)

SOURCE = "mast"
SEARCH_URL = "https://mast.stsci.edu/search/roman/api/v0.1/search"
PAGE = 5000        # rows per request; MAST takes 15 to 25 seconds to answer one
PAUSE_S = 1.0      # between two requests of one pull
TRIES = 3          # per request; the service answers a 5xx or drops the connection now and then

# Files are listed some hours after they are made, so each incremental read goes back a little
# before the newest one it already holds.
OVERLAP = dt.timedelta(days=3)

EXPOSURES = [{"detector": "WFI01"}, {"exposure_type": "WFI_IMAGE"}]
_EXPOSURE_COLS = [
    "fileSetName", "productLevel", "program", "program_title", "program_category",
    "optical_element", "exposure_start_time", "exposure_time", "ra", "dec", "pa_aperture",
    "access", "visit_id", "filedate",
]
_OUTLINE_COLS = ["fileSetName", "detector", "s_region"]
VISITS_PER_REQUEST = 60

# The far corner of the detector array is 0.66 deg from the centre of WFI01.
REACH_DEG = 0.7

_NAME = re.compile(r"^(r\d+_\d+)_wfi(\d\d)_")


class RomanSearchError(RuntimeError):
    """MAST answered with something that is not a page of results."""


class MastSearch:
    """MAST's Roman search, one page at a time, counting what it downloads."""

    def __init__(self, session=None, pause_s: float = PAUSE_S):
        self.session = session or requests.Session()
        self.pause_s = pause_s
        self.bytes = 0
        self._asked = False

    def ask(self, body: dict) -> dict:
        for attempt in range(1, TRIES + 1):
            if self._asked:
                time.sleep(self.pause_s * attempt)
            self._asked = True
            try:
                resp = self.session.post(
                    SEARCH_URL, json=body, timeout=runlog.TIMEOUT_S,
                    headers={"User-Agent": runlog.USER_AGENT},
                )
                resp.raise_for_status()
                self.bytes += len(resp.content)
                return resp.json()
            except (requests.RequestException, ValueError) as exc:
                # a 4xx is our mistake and will not improve; anything else is worth another try
                code = getattr(getattr(exc, "response", None), "status_code", None)
                if attempt == TRIES or (code is not None and 400 <= code < 500):
                    raise
                logger.warning("roman search: attempt %d failed (%s); retrying", attempt, exc)
        raise AssertionError("unreachable")

    def count(self, conditions: list[dict]) -> int:
        got = self.ask({"count_only": True, "conditions": conditions}).get("totalResults")
        if not isinstance(got, int):
            raise RomanSearchError(f"no count in MAST's answer for {conditions!r}")
        return got

    def rows(self, conditions: list[dict], columns: list[str]) -> Iterator[dict]:
        """Every matching row, sorted by name so that pages neither overlap nor skip."""
        offset = 0
        while True:
            page = self.ask({
                "conditions": conditions, "select_cols": columns, "limit": PAGE,
                "offset": offset, "skip_count": True, "sort_by": ["fileSetName"],
                "sort_desc": [False],
            }).get("results")
            if not isinstance(page, list):
                raise RomanSearchError(f"no results in MAST's answer for {conditions!r}")
            yield from page
            if len(page) < PAGE:
                return
            offset += PAGE


# --- parsing ------------------------------------------------------------------


def parse_time(value: str) -> dt.datetime:
    """MAST's UTC times carry seven decimals and no zone: '2026-11-09T11:58:00.5170000'."""
    whole, _, fraction = value.strip().rstrip("Z").partition(".")
    micros = int((fraction + "000000")[:6]) if fraction else 0
    return dt.datetime.fromisoformat(whole).replace(microsecond=micros, tzinfo=dt.UTC)


def parse_corners(s_region: str | None) -> list[float] | None:
    """The four corners of 'POLYGON ICRS  ra dec ra dec ra dec ra dec', or None for any other
    shape (none was seen in 15,448 rows on 2026-12-22)."""
    parts = (s_region or "").split()
    if len(parts) != 10 or parts[0].upper() != "POLYGON" or parts[1].upper() != "ICRS":
        return None
    try:
        return [float(p) for p in parts[2:]]
    except ValueError:
        return None


def pointing_key(ra: float, dec: float, angle: float | None, started_at: dt.datetime) -> str:
    """Exposures that share this share their detector outlines: the position to 2 arcsec, the
    angle to 0.1 deg, and the day, because the published layout changed from week to week."""
    return (f"{round(ra * 1800)}/{round(dec * 1800)}/{round((angle or 0.0) * 10)}/"
            f"{started_at:%Y-%m-%d}")


def parse_exposure(row: dict) -> dict:
    match = _NAME.match(row["fileSetName"])
    if match is None:
        raise RomanSearchError(f"unexpected Roman file name {row['fileSetName']!r}")
    started_at = parse_time(row["exposure_start_time"])
    ra, dec = float(row["ra"]), float(row["dec"])
    return {
        "exposure_name": match.group(1),
        "visit_id": row["visit_id"],
        "program": int(row["program"]),
        "program_title": row["program_title"],
        "program_category": row["program_category"],
        "filter": row["optical_element"],
        "started_at": started_at,
        "exposure_s": row["exposure_time"],
        "calibrated": "2" in re.split(r"\D+", str(row["productLevel"])),
        "access": row["access"],
        "file_date": parse_time(row["filedate"]),
        "ra": ra,
        "dec": dec,
        "key": pointing_key(ra, dec, row["pa_aperture"], started_at),
    }


# --- exposures ----------------------------------------------------------------


def _land(conn, run_id: int, exposures: list[dict]) -> None:
    """Upsert exposures and the pointings they belong to. The caller owns the transaction."""
    if not exposures:
        return
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO roman_pointing (pointing_key, ra_deg, dec_deg) "
            "VALUES (%(key)s, %(ra)s, %(dec)s) ON CONFLICT (pointing_key) DO NOTHING",
            list({e["key"]: e for e in exposures}.values()),
        )
        cur.executemany(
            """
            INSERT INTO roman_exposure
                (exposure_name, visit_id, program, program_title, program_category, filter,
                 started_at, exposure_s, calibrated, access, file_date, pointing_id, ingest_run_id)
            SELECT %(exposure_name)s, %(visit_id)s, %(program)s, %(program_title)s,
                   %(program_category)s, %(filter)s, %(started_at)s, %(exposure_s)s,
                   %(calibrated)s, %(access)s, %(file_date)s, p.pointing_id, %(run)s
            FROM roman_pointing p WHERE p.pointing_key = %(key)s
            ON CONFLICT (exposure_name) DO UPDATE SET
                visit_id = EXCLUDED.visit_id, program = EXCLUDED.program,
                program_title = EXCLUDED.program_title,
                program_category = EXCLUDED.program_category, filter = EXCLUDED.filter,
                started_at = EXCLUDED.started_at, exposure_s = EXCLUDED.exposure_s,
                calibrated = EXCLUDED.calibrated, access = EXCLUDED.access,
                file_date = EXCLUDED.file_date, pointing_id = EXCLUDED.pointing_id,
                ingest_run_id = EXCLUDED.ingest_run_id
            """,
            [{**e, "run": run_id} for e in exposures],
        )


def _held(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM roman_exposure")
        return cur.fetchone()[0]


def _drop_unlisted(conn, names: set[str]) -> int:
    """Delete exposures MAST no longer lists, and pointings left with none."""
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM roman_exposure e WHERE NOT EXISTS "
            "(SELECT 1 FROM unnest(%s::text[]) AS listed(name) WHERE name = e.exposure_name)",
            (sorted(names),),
        )
        dropped = cur.rowcount
        cur.execute(
            "DELETE FROM roman_pointing p WHERE NOT EXISTS "
            "(SELECT 1 FROM roman_exposure e WHERE e.pointing_id = p.pointing_id)"
        )
    return dropped


def sync_exposures(conn, mast: MastSearch, run_id: int) -> tuple[int, str]:
    """Bring roman_exposure level with MAST's list; returns (rows read, a note for the ledger).
    The caller owns the transaction."""
    with conn.cursor() as cur:
        cur.execute("SELECT max(file_date) FROM roman_exposure")
        newest = cur.fetchone()[0]
    read = 0
    if newest is not None:
        since = (newest - OVERLAP).strftime("%Y-%m-%dT%H:%M:%S")
        fresh = [parse_exposure(r) for r in
                 mast.rows([*EXPOSURES, {"filedate": f">{since}"}], _EXPOSURE_COLS)]
        _land(conn, run_id, fresh)
        read = len(fresh)
        listed = mast.count(EXPOSURES)
        if _held(conn) == listed:
            return read, f"files made since {since}"
        logger.info("roman: %d exposures held, MAST lists %d; reading the whole list",
                    _held(conn), listed)
    # The first run, or a list that changed under us (a file withdrawn, a gap longer than the
    # overlap): read all of it, and let go of what it no longer has.
    listed = mast.count(EXPOSURES)
    everything = [parse_exposure(r) for r in mast.rows(EXPOSURES, _EXPOSURE_COLS)]
    names = {e["exposure_name"] for e in everything}
    _land(conn, run_id, everything)
    note = "whole list"
    if len(names) >= listed:  # a short read must not be taken for withdrawn files
        dropped = _drop_unlisted(conn, names)
        if dropped:
            note += f"; {dropped} exposures no longer listed"
    else:
        note += f"; read {len(names)} of {listed}, so nothing was dropped"
    return read + len(everything), note


def _pull(conn, endpoint: str, min_interval: dt.timedelta | None, work) -> int:
    """Run one ledgered pull: ``work(mast, run_id)`` returns (rows, note)."""
    if min_interval is None:
        run_id = runlog.start_run(conn, SOURCE, endpoint)
    else:
        run_id = runlog.begin_unless_fresh(conn, SOURCE, endpoint, min_interval)
        if run_id is None:
            logger.info("%s/%s: skipped, fresh run within %s", SOURCE, endpoint, min_interval)
            return 0
    mast = MastSearch()
    try:
        rows, note = work(mast, run_id)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        runlog.finish_run(conn, run_id, rows=0, bytes_dl=mast.bytes, status="error",
                          notes=str(exc)[:2000])
        raise
    runlog.finish_run(conn, run_id, rows=rows, bytes_dl=mast.bytes, status="ok", notes=note)
    logger.info("%s/%s: %d rows (%s)", SOURCE, endpoint, rows, note)
    return rows


def run_roman_exposures(conn) -> int:
    return _pull(conn, "roman_exposures", runlog.DAILY,
                 lambda mast, run_id: sync_exposures(conn, mast, run_id))


# --- detector outlines --------------------------------------------------------

# Every catalogued position in tonight's landings, not the graph's stars: this runs before the
# graph is rebuilt, and a host that arrived tonight should not wait a day for its coverage.
_POSITION_TABLES = (
    "raw_ps", "raw_pscomppars", "raw_koi_cumulative", "raw_nea_toi", "raw_exofop_ctoi",
)


def unit_vectors(ra_deg, dec_deg) -> np.ndarray:
    ra, dec = np.radians(np.asarray(ra_deg, float)), np.radians(np.asarray(dec_deg, float))
    return np.stack([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)], axis=-1)


def catalogued_positions(conn) -> np.ndarray:
    """Unit vectors of every distinct position (to 0.0001 deg) in the newest catalog landings."""
    found: set[tuple[float, float]] = set()
    with conn.cursor() as cur:
        for table in _POSITION_TABLES:
            cur.execute(
                f"""
                SELECT DISTINCT round(ra_deg, 4), round(dec_deg, 4) FROM {table}
                WHERE ra_deg IS NOT NULL AND dec_deg IS NOT NULL AND ingest_run_id = (
                    SELECT max(r.ingest_run_id) FROM {table} r
                    JOIN ingest_run i USING (ingest_run_id) WHERE i.status = 'ok')
                """
            )
            found.update((float(ra), float(dec)) for ra, dec in cur.fetchall())
    if not found:
        return np.empty((0, 3))
    ra, dec = zip(*sorted(found), strict=True)
    return unit_vectors(ra, dec)


def outlines_due(conn, stars: np.ndarray) -> list[dict]:
    """The pointings whose outlines are missing, or older than their exposure's current file, and
    that have a catalogued star in reach. Each comes with the exposure that will speak for it."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT p.pointing_id, p.ra_deg, p.dec_deg, e.exposure_name, e.visit_id, e.file_date
            FROM roman_pointing p
            JOIN LATERAL (
                SELECT exposure_name, visit_id, file_date FROM roman_exposure
                WHERE pointing_id = p.pointing_id AND calibrated AND access = 'PUBLIC'
                ORDER BY (exposure_name = p.exemplar) DESC NULLS LAST, exposure_name LIMIT 1
            ) e ON true
            WHERE p.outlined_from IS NULL OR e.file_date > p.outlined_from
            ORDER BY e.visit_id, p.pointing_id
            """
        )
        rows = cur.fetchall()
    if not rows or not len(stars):
        return []
    centres = unit_vectors([r[1] for r in rows], [r[2] for r in rows])
    limit = np.cos(np.radians(REACH_DEG))
    return [
        {"pointing_id": r[0], "exemplar": r[3], "visit_id": r[4], "file_date": r[5]}
        for r, centre in zip(rows, centres, strict=True)
        if (stars @ centre).max() > limit
    ]


def fetch_outlines(conn, mast: MastSearch, due: list[dict]) -> int:
    """Read the 18 outlines of each due pointing, whole visits at a time, and commit after each
    batch so that a backfill cut short carries on the next night. Returns the pointings done."""
    by_visit: dict[str, list[dict]] = {}
    for d in due:
        by_visit.setdefault(d["visit_id"], []).append(d)
    visits = sorted(by_visit)
    done = 0
    for i in range(0, len(visits), VISITS_PER_REQUEST):
        batch = visits[i:i + VISITS_PER_REQUEST]
        wanted = {d["exemplar"]: d for v in batch for d in by_visit[v]}
        corners: dict[str, dict[int, list[float]]] = {}
        for row in mast.rows(
            [{"visit_id": ",".join(batch)}, {"exposure_type": "WFI_IMAGE"}], _OUTLINE_COLS
        ):
            match = _NAME.match(row["fileSetName"])
            outline = parse_corners(row["s_region"])
            if match and outline and match.group(1) in wanted:
                corners.setdefault(match.group(1), {})[int(match.group(2))] = outline
        with conn.cursor() as cur:
            for name, detectors in corners.items():
                d = wanted[name]
                cur.execute("DELETE FROM roman_footprint WHERE pointing_id = %s",
                            (d["pointing_id"],))
                cur.executemany(
                    "INSERT INTO roman_footprint (pointing_id, detector, corners) "
                    "VALUES (%s, %s, %s)",
                    [(d["pointing_id"], n, c) for n, c in sorted(detectors.items())],
                )
                cur.execute(
                    "UPDATE roman_pointing SET exemplar = %s, outlined_from = %s "
                    "WHERE pointing_id = %s",
                    (name, d["file_date"], d["pointing_id"]),
                )
        conn.commit()
        done += len(corners)
        missing = len(wanted) - len(corners)
        if missing:
            logger.warning("roman: MAST listed no outlines for %d of %d exposures; "
                           "they are asked for again next time", missing, len(wanted))
    return done


def run_roman_footprints(conn) -> int:
    """No freshness gate: the pointings that still need an outline are the gate, and a night with
    none makes no request and no ledger row."""
    due = outlines_due(conn, catalogued_positions(conn))
    conn.commit()
    if not due:
        logger.info("%s/roman_footprints: every pointing near a catalogued star is outlined",
                    SOURCE)
        return 0

    def work(mast: MastSearch, run_id: int) -> tuple[int, str]:
        done = fetch_outlines(conn, mast, due)
        return done, f"outlines of {done} of {len(due)} pointings"

    return _pull(conn, "roman_footprints", None, work)
