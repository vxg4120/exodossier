"""Catalog loaders: land each source's raw CSV verbatim, once, politely, ledgered.

Six bulk pulls feed Wave 1:
  - ExoFOP TESS TOI list  (download_toi.php CSV)
  - ExoFOP TESS CTOI list (download_ctoi.php CSV)
  - NASA Exoplanet Archive TAP `toi`, `cumulative` (KOI), `ps`, `pscomppars` (ADQL, format=csv)
and two incremental ones, last because they look at the positions the six just landed, list what
the Roman telescope has imaged (ingest/roman.py).

Every pull goes through ingest.runlog.polite_get (runlog.DAILY 20h gate, User-Agent, ledger row).
Each source's typed identity/attribute columns are projected out of the CSV by header name; the
ENTIRE raw row is also kept verbatim in the `extra` JSONB column (provenance discipline). A single
malformed numeric/date cell degrades to NULL (logged) rather than aborting a ~7k/40k-row load.

An answer that is not the whole table is refused, whatever its HTTP status says: an error page, a
header with no rows under it, a file cut off inside a row, or fewer than 90% of the rows of the
last good pull. The ledger then says 'error', so the graph keeps the previous snapshot and the next
run asks again. A table that really shrank by that much has to be accepted once, by its endpoint's
name in the ledger: ``EXO_ACCEPT_SHRINK=tap_ps python scripts/ingest_all.py``. From then on its new
size is the one that counts.

A landing made before this file asked for a column is not fresh, however recent it is: the first run
after such a change asks the Archive again.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import os
import urllib.parse

from psycopg.types.json import Jsonb

from ingest import roman, runlog

logger = logging.getLogger(__name__)

MIN_INTERVAL = runlog.DAILY

# The lists grow, and lose a planet or a TOI now and then, so a pull with a smaller share than this
# of the last good one's rows is taken for half an answer.
MIN_SHARE = 0.9
ACCEPT_SHRINK = "EXO_ACCEPT_SHRINK"  # endpoints, comma separated

EXOFOP_TOI_URL = "https://exofop.ipac.caltech.edu/tess/download_toi.php?sort=toi&output=csv"
EXOFOP_CTOI_URL = "https://exofop.ipac.caltech.edu/tess/download_ctoi.php?sort=ctoi&output=csv"
NEA_TAP_URL = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"


def _margins(*columns: str, mark: str = "err") -> str:
    """What to add to a column list for the published uncertainty of ``columns``: *err1 is how much
    larger the value can be, *err2 how much smaller (a negative number)."""
    return "".join(f",{c}{mark}1,{c}{mark}2" for c in columns)


_PLANET_MARGINS = _margins(
    "pl_orbper", "pl_rade", "pl_bmasse", "pl_orbsmax", "pl_trandep", "pl_trandur", "pl_tranmid",
    "st_teff", "st_logg", "st_rad", "st_mass", "sy_dist")

# ADQL for each Archive table (explicit column lists keep the CSV narrow and stable).
NEA_QUERIES = {
    "toi": (
        "select toi,toipfx,tid,ctoi_alias,tfopwg_disp,pl_orbper,pl_trandurh,pl_trandep,"
        "pl_rade,pl_tranmid,st_teff,st_logg,st_rad,st_tmag,ra,dec,rowupdate"
        + _margins("pl_orbper", "pl_trandurh", "pl_trandep", "pl_rade", "pl_tranmid", "st_teff",
                   "st_logg", "st_rad")
        + " from toi"
    ),
    "cumulative": (
        "select kepid,kepoi_name,kepler_name,koi_disposition,koi_pdisposition,koi_period,"
        "koi_duration,koi_depth,koi_prad,koi_time0bk,koi_steff,koi_slogg,koi_srad,koi_kepmag,"
        "ra,dec"
        + _margins("koi_period", "koi_duration", "koi_depth", "koi_prad", "koi_time0bk",
                   "koi_steff", "koi_slogg", "koi_srad", mark="_err")
        + " from cumulative"
    ),
    # The Archive marks a value that is a limit rather than a measurement in its own *lim column
    # (1 = upper limit, -1 = lower limit, 0 = neither), so each value travels with its flag.
    "ps": (
        "select pl_name,hostname,tic_id,gaia_dr3_id,hd_name,hip_name,default_flag,soltype,"
        "pl_controv_flag,pl_orbper,pl_orbperlim,pl_rade,pl_radelim,pl_trandep,pl_trandeplim,"
        "pl_trandur,pl_trandurlim,pl_tranmid,st_teff,st_tefflim,st_logg,st_logglim,"
        "st_rad,st_radlim,sy_vmag,sy_tmag,ra,dec,disc_facility,pl_refname,st_refname,pl_pubdate,"
        "discoverymethod,disc_year,pl_bmasse,pl_bmasselim,pl_bmassprov,pl_orbsmax,pl_orbsmaxlim,"
        f"st_mass,st_masslim,sy_dist,sy_refname,releasedate{_PLANET_MARGINS} from ps"
    ),
    # The composite takes each value from whichever publication (or calculation) the Archive
    # prefers, and says which in that value's *_reflink column.
    "pscomppars": (
        "select pl_name,hostname,tic_id,gaia_dr3_id,hd_name,hip_name,pl_controv_flag,"
        "pl_orbper,pl_orbperlim,pl_orbper_reflink,pl_rade,pl_radelim,pl_rade_reflink,"
        "pl_trandep,pl_trandeplim,pl_trandep_reflink,pl_trandur,pl_trandurlim,pl_trandur_reflink,"
        "pl_tranmid,pl_tranmid_reflink,st_teff,st_tefflim,st_teff_reflink,"
        "st_logg,st_logglim,st_logg_reflink,st_rad,st_radlim,st_rad_reflink,"
        "sy_vmag,sy_vmag_reflink,sy_tmag,sy_tmag_reflink,ra,dec,disc_facility,"
        "discoverymethod,disc_year,pl_bmasse,pl_bmasselim,pl_bmassprov,pl_bmasse_reflink,"
        "pl_orbsmax,pl_orbsmaxlim,pl_orbsmax_reflink,st_mass,st_masslim,st_mass_reflink,"
        f"sy_dist,sy_dist_reflink{_PLANET_MARGINS} from pscomppars"
    ),
}

# Column maps: (typed_column, csv_header, kind). kind in {int, num, text}. The header is matched
# case-insensitively; unmatched headers still land verbatim in `extra`.
_EXOFOP_TOI_COLS = [
    ("toi", "TOI", "text"),
    ("tic_id", "TIC ID", "int"),
    ("tfopwg_disposition", "TFOPWG Disposition", "text"),
    ("tess_disposition", "TESS Disposition", "text"),
    ("period_days", "Period (days)", "num"),
    ("duration_hr", "Duration (hours)", "num"),
    ("depth_ppm", "Depth (ppm)", "num"),
    ("planet_radius_re", "Planet Radius (R_Earth)", "num"),
    ("epoch_bjd", "Epoch (BJD)", "num"),
    ("teff_k", "Stellar Eff Temp (K)", "num"),
    ("logg", "Stellar log(g) (cm/s^2)", "num"),
    ("rstar_rsun", "Stellar Radius (R_Sun)", "num"),
    ("tmag", "TESS Mag", "num"),
    ("ra_deg", "RA", "num"),         # sexagesimal in the TOI CSV -> NULL (TOI joins by TIC)
    ("dec_deg", "Dec", "num"),
]
_EXOFOP_CTOI_COLS = [
    ("ctoi", "CTOI", "text"),
    ("tic_id", "TIC ID", "int"),
    ("promoted_to_toi", "Promoted to TOI", "text"),
    ("user_disposition", "User Disposition", "text"),
    ("period_days", "Period (days)", "num"),
    ("duration_hr", "Duration (hrs)", "num"),
    ("depth_ppm", "Depth ppm", "num"),
    ("planet_radius_re", "Planet Radius (R_Earth)", "num"),
    ("epoch_bjd", "Transit Epoch (BJD)", "num"),
    ("tmag", "TESS Mag", "num"),
    ("ra_deg", "RA", "num"),
    ("dec_deg", "Dec", "num"),
]
_NEA_TOI_COLS = [
    ("toi", "toi", "text"),
    ("tid", "tid", "int"),
    ("tfopwg_disp", "tfopwg_disp", "text"),
    ("period_days", "pl_orbper", "num"),
    ("duration_hr", "pl_trandurh", "num"),
    ("depth_ppm", "pl_trandep", "num"),
    ("planet_radius_re", "pl_rade", "num"),
    ("epoch_bjd", "pl_tranmid", "num"),
    ("teff_k", "st_teff", "num"),
    ("logg", "st_logg", "num"),
    ("rstar_rsun", "st_rad", "num"),
    ("tmag", "st_tmag", "num"),
    ("ra_deg", "ra", "num"),
    ("dec_deg", "dec", "num"),
]
_KOI_COLS = [
    ("kepid", "kepid", "int"),
    ("kepoi_name", "kepoi_name", "text"),
    ("kepler_name", "kepler_name", "text"),
    ("koi_disposition", "koi_disposition", "text"),
    ("koi_pdisposition", "koi_pdisposition", "text"),
    ("period_days", "koi_period", "num"),
    ("duration_hr", "koi_duration", "num"),
    ("depth_ppm", "koi_depth", "num"),
    ("planet_radius_re", "koi_prad", "num"),
    ("epoch_bjd", "koi_time0bk", "bkjd"),  # BKJD: BJD - 2454833.0, converted on load
    ("teff_k", "koi_steff", "num"),
    ("logg", "koi_slogg", "num"),
    ("rstar_rsun", "koi_srad", "num"),
    ("kepmag", "koi_kepmag", "num"),
    ("ra_deg", "ra", "num"),
    ("dec_deg", "dec", "num"),
]
_PS_COLS = [
    ("pl_name", "pl_name", "text"),
    ("hostname", "hostname", "text"),
    ("tic_id", "tic_id", "tic"),
    ("gaia_id", "gaia_dr3_id", "text"),
    ("hd_name", "hd_name", "text"),
    ("hip_name", "hip_name", "text"),
    ("default_flag", "default_flag", "int"),
    ("soltype", "soltype", "text"),
    ("pl_controv_flag", "pl_controv_flag", "int"),
    ("period_days", "pl_orbper", "num"),
    ("planet_radius_re", "pl_rade", "num"),
    ("depth_pct", "pl_trandep", "num"),
    ("duration_hr", "pl_trandur", "num"),
    ("epoch_bjd", "pl_tranmid", "num"),
    ("teff_k", "st_teff", "num"),
    ("logg", "st_logg", "num"),
    ("rstar_rsun", "st_rad", "num"),
    ("vmag", "sy_vmag", "num"),
    ("tmag", "sy_tmag", "num"),
    ("ra_deg", "ra", "num"),
    ("dec_deg", "dec", "num"),
    ("disc_facility", "disc_facility", "text"),
    ("pl_refname", "pl_refname", "text"),
    ("st_refname", "st_refname", "text"),
    ("pl_pubdate", "pl_pubdate", "text"),
    ("discovery_method", "discoverymethod", "text"),
    ("disc_year", "disc_year", "int"),
    ("planet_mass_me", "pl_bmasse", "num"),
    ("mass_provenance", "pl_bmassprov", "text"),
    ("semi_major_axis_au", "pl_orbsmax", "num"),
    ("mstar_msun", "st_mass", "num"),
    ("distance_pc", "sy_dist", "num"),
]
_PSCOMPPARS_COLS = [
    ("pl_name", "pl_name", "text"),
    ("hostname", "hostname", "text"),
    ("tic_id", "tic_id", "tic"),
    ("gaia_id", "gaia_dr3_id", "text"),
    ("hd_name", "hd_name", "text"),
    ("hip_name", "hip_name", "text"),
    ("period_days", "pl_orbper", "num"),
    ("planet_radius_re", "pl_rade", "num"),
    ("depth_pct", "pl_trandep", "num"),
    ("duration_hr", "pl_trandur", "num"),
    ("epoch_bjd", "pl_tranmid", "num"),
    ("teff_k", "st_teff", "num"),
    ("logg", "st_logg", "num"),
    ("rstar_rsun", "st_rad", "num"),
    ("vmag", "sy_vmag", "num"),
    ("tmag", "sy_tmag", "num"),
    ("ra_deg", "ra", "num"),
    ("dec_deg", "dec", "num"),
    ("disc_facility", "disc_facility", "text"),
    ("discovery_method", "discoverymethod", "text"),
    ("disc_year", "disc_year", "int"),
    ("planet_mass_me", "pl_bmasse", "num"),
    ("mass_provenance", "pl_bmassprov", "text"),
    ("semi_major_axis_au", "pl_orbsmax", "num"),
    ("mstar_msun", "st_mass", "num"),
    ("distance_pc", "sy_dist", "num"),
]


BKJD_OFFSET = 2454833.0


def _coerce(kind: str, value: str | None):
    """Coerce one CSV cell to its column type. Un-coercible typed values degrade to NULL so a
    single bad cell never aborts a bulk load; parse_rows counts and reports them.

    kind 'tic' strips the Archive's "TIC " prefix (the ps/pscomppars tic_id column ships as
    "TIC 158722002", not a bare integer) before parsing the digits.
    """
    value = (value or "").strip()
    if value == "":
        return None
    try:
        if kind == "tic":
            digits = value.upper().removeprefix("TIC").strip()
            return int(digits) if digits.isdigit() else None
        if kind == "int":
            return int(float(value))  # tolerate '12345.0'
        if kind == "num":
            return float(value)
        if kind == "bkjd":
            # The Kepler KOI table gives transit epochs in BKJD (BJD - 2454833.0); every other
            # source, and the epoch_bjd column itself, is plain BJD.
            return float(value) + BKJD_OFFSET
    except ValueError:
        return None
    return value


def parse_rows(text: str, colmap: list[tuple[str, str, str]]) -> list[dict]:
    """Parse CSV text into landing dicts: one per row, with typed columns projected out of the CSV
    by (case-insensitive) header name plus an `extra` dict holding the entire raw row verbatim.

    Text that is not the table raises, so that the caller can ledger the failure instead of landing
    it: the NASA TAP service's own errors, any other page (HTML, JSON), a header with no rows under
    it, and a file that ends inside a row.
    """
    head = text.lstrip()[:200].upper()
    if head.startswith("ERROR") or "<VOTABLE" in head:
        raise ValueError(f"source returned a non-CSV error payload: {text[:300]!r}")
    reader = csv.DictReader(io.StringIO(text))
    header_lookup = {h.strip().lower(): h for h in (reader.fieldnames or [])}
    key = colmap[0][1]  # every map begins with the column that names the row
    if key.lower() not in header_lookup:
        raise ValueError(f"source returned no {key!r} column: {text[:300]!r}")
    plan = [
        (typed, header_lookup[header.lower()], kind)
        for typed, header, kind in colmap
        if header.lower() in header_lookup
    ]
    rows = []
    dropped: dict[str, list] = {}  # source column -> [count, kind, first value]
    for raw_row in reader:
        typed = {}
        for typed_col, src, kind in plan:
            cell = (raw_row.get(src) or "").strip()
            typed[typed_col] = value = _coerce(kind, cell)
            if value is None and cell:
                dropped.setdefault(src, [0, kind, cell])[0] += 1
        typed["extra"] = {k: v for k, v in raw_row.items() if k is not None}
        rows.append(typed)
    if not rows:
        raise ValueError(f"source returned a header and no rows: {text[:300]!r}")
    if not text.endswith("\n") and None in rows[-1]["extra"].values():
        raise ValueError(f"source's table ends inside row {len(rows):,}")
    # One line per column, not per cell: the TOI list's sexagesimal RA/Dec once wrote 16,296
    # lines into every nightly log, and its rotation then kept about ten days of history.
    for src, (count, kind, example) in dropped.items():
        logger.warning(
            "dropping %d unparseable %s cells in %s -> NULL (e.g. %r)", count, kind, src, example
        )
    return rows


def _land(conn, table: str, rows: list[dict], colmap, run_id: int) -> int:
    typed_cols = [c[0] for c in colmap]
    all_cols = [*typed_cols, "extra", "ingest_run_id"]
    placeholders = ", ".join(["%s"] * len(all_cols))
    sql = f"INSERT INTO {table} ({', '.join(all_cols)}) VALUES ({placeholders})"
    with conn.cursor() as cur:
        for row in rows:
            values = [row.get(c) for c in typed_cols]
            values.append(Jsonb(row.get("extra", {})))
            values.append(run_id)
            cur.execute(sql, values)
    conn.commit()
    return len(rows)


def _check_size(conn, source: str, endpoint: str, rows: int) -> None:
    """Raise when a pull is much shorter than the last good one (see the module docstring). Runs
    that landed nothing are passed over: until 2026-12-22 a header alone was ledgered as 'ok'."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT rows_ingested FROM ingest_run WHERE source = %s AND endpoint = %s "
            "AND status = 'ok' AND rows_ingested > 0 ORDER BY ingest_run_id DESC LIMIT 1",
            (source, endpoint),
        )
        last = cur.fetchone()
    if last is None or rows >= MIN_SHARE * last[0]:
        return
    if endpoint in [e.strip() for e in os.environ.get(ACCEPT_SHRINK, "").split(",")]:
        logger.warning("%s/%s: %d rows accepted in place of %d, as %s says",
                       source, endpoint, rows, last[0], ACCEPT_SHRINK)
        return
    raise ValueError(
        f"{rows:,} rows, and {last[0]:,} in the last good pull: refused as cut off. If the table "
        f"really shrank, run this once with {ACCEPT_SHRINK}={endpoint}"
    )


def _run(conn, source, endpoint, url, table, colmap, min_interval=MIN_INTERVAL) -> int:
    """Pull one source, land it verbatim, and close the ledger row. Returns rows landed (0 if the
    pull was skipped as fresh)."""
    resp = runlog.polite_get(conn, source, endpoint, url, min_interval)
    if resp is None:
        logger.info("%s/%s: skipped, fresh run within %s", source, endpoint, min_interval)
        return 0
    try:
        rows = parse_rows(resp.text, colmap)
        _check_size(conn, source, endpoint, len(rows))
        n = _land(conn, table, rows, colmap, resp.exo_run_id)
    except Exception as exc:
        conn.rollback()
        runlog.finish_run(
            conn, resp.exo_run_id, rows=0, bytes_dl=resp.exo_bytes, status="error",
            notes=str(exc)[:2000],
        )
        raise
    runlog.finish_run(conn, resp.exo_run_id, rows=n, bytes_dl=resp.exo_bytes, status="ok")
    logger.info("%s/%s: landed %d rows into %s", source, endpoint, n, table)
    return n


def _tap_url(table: str) -> str:
    q = urllib.parse.urlencode({"query": NEA_QUERIES[table], "format": "csv"})
    return f"{NEA_TAP_URL}?{q}"


def _not_landed(conn, table: str, query: str) -> set[str]:
    """The columns ``query`` asks for that the last good landing in ``table`` does not have."""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT extra FROM {table} WHERE ingest_run_id = (SELECT max(r.ingest_run_id) "
            f"FROM {table} r JOIN ingest_run i USING (ingest_run_id) WHERE i.status = 'ok') LIMIT 1"
        )
        landed = cur.fetchone()
    if landed is None:
        return set()
    return set(query.removeprefix("select ").partition(" from ")[0].split(",")) - set(landed[0])


def _run_tap(conn, name: str, table: str, colmap) -> int:
    """Pull one of the Archive's tables by the ``name`` it has there.

    The server deploys between two nightlies. With the morning's pull taken for fresh, the first
    rebuild of a version that reads more columns did without them until the next morning: 1,557
    radii that NASA had calculated stood as measured, and no planet had been found by
    microlensing."""
    missing = _not_landed(conn, table, NEA_QUERIES[name])
    if missing:
        logger.info("nea/tap_%s: asked for again, the last landing has no %s", name,
                    ", ".join(sorted(missing)))
    return _run(conn, "nea", f"tap_{name}", _tap_url(name), table, colmap,
                dt.timedelta(0) if missing else MIN_INTERVAL)


def run_exofop_toi(conn) -> int:
    return _run(conn, "exofop", "toi_csv", EXOFOP_TOI_URL, "raw_exofop_toi", _EXOFOP_TOI_COLS)


def run_exofop_ctoi(conn) -> int:
    return _run(conn, "exofop", "ctoi_csv", EXOFOP_CTOI_URL, "raw_exofop_ctoi", _EXOFOP_CTOI_COLS)


def run_nea_toi(conn) -> int:
    return _run_tap(conn, "toi", "raw_nea_toi", _NEA_TOI_COLS)


def run_koi_cumulative(conn) -> int:
    return _run_tap(conn, "cumulative", "raw_koi_cumulative", _KOI_COLS)


def run_ps(conn) -> int:
    return _run_tap(conn, "ps", "raw_ps", _PS_COLS)


def run_pscomppars(conn) -> int:
    return _run_tap(conn, "pscomppars", "raw_pscomppars", _PSCOMPPARS_COLS)


ALL_LOADERS = [
    run_exofop_toi,
    run_exofop_ctoi,
    run_nea_toi,
    run_koi_cumulative,
    run_ps,
    run_pscomppars,
    roman.run_roman_exposures,
    roman.run_roman_footprints,
]
