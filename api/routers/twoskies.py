"""GET /api/twoskies/* -- the Follow-up bridge: the exoplanet catalog meets the satellite catalog.

One view over two databases, framed from the exoplanet follow-up observer's chair. ExoDossier's own
identity graph (``exo``) knows where the interesting candidates sit on the sky; the satellite
identity graph (``oei``, read-only) knows where ~16k LEO objects are right now. This module joins
them: when you point a ground-based telescope at one of these candidates to confirm it, which
tracked satellites cross its line of sight during the window -- and who owns them.

The honest science (framed everywhere, never overclaimed):
  * TESS itself is largely immune. TESS observes from a high lunar-resonant orbit far above LEO;
    megaconstellations do not streak its frames. The real contamination target is GROUND-BASED
    follow-up -- the TFOP network and wide-field surveys that confirm TESS candidates from Earth.
  * Positions are ILLUSTRATIVE. The element sets are refreshed from CelesTrak twice a day and from
    Space-Track once a day, and most have an epoch within the last day or two, but each one is
    propagated forward from its own epoch, so positions carry along-track error of many km
    (arcminutes to degrees on the sky). This answers "roughly which objects sweep this patch of
    sky", not operational, collision-grade questions. Objects with a recorded decay are left out.
  * Frames are approximate: SGP4's own axes (TEME) are taken as the equator and equinox of date, to
    which a target's J2000 position is carried. Nutation, aberration and refraction are left out.
  * A satellite leaves a streak only while the Sun lights it and the sky is dark. Most satellites
    that cross a target late at night are in the Earth's shadow, so each pass says whether it is
    sunlit, and the window says whether the site is dark.

Three endpoints:
  * ``/targets``               -- ExoDossier's own exoplanet hosts (famous + conflict-flagged) with
                                  coordinates, read from the local ``exo`` graph.
  * ``/congestion-astronomy``  -- the megaconstellation-vs-astronomy panel over the ``oei`` catalog.
  * ``/passes``                -- THE bridge: SGP4-propagate the LEO catalog (``oei``) over a window
                                  and return satellites whose apparent (topocentric) path comes
                                  within ``sep_deg`` of the target sightline while the target is up,
                                  which of them are in sunlight, and whether the site is dark.

Compute is bounded: the LEO-payload catalog (~16k objects) is cached as pre-built SGP4 records. A
coarse time grid finds the stretches of path that may come close enough (``_approaches``), and only
those are followed second by second, so a request runs in ~1-3s, not minutes. Timing is logged.
"""

import datetime as dt
import logging
import math
import threading
import time
from collections import Counter
from collections.abc import Container
from contextlib import contextmanager
from typing import Annotated, NamedTuple

import numpy as np
import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from sgp4.api import WGS72, Satrec, SatrecArray

from api.cache import RefreshingCache
from api.deps import get_db, get_oei_db
from api.queries import _DISPO_CTE, with_preferred_ids

router = APIRouter(prefix="/twoskies", tags=["twoskies"])
log = logging.getLogger("twoskies")

_TWO_PI = 2.0 * math.pi
# Julian date of 1949-12-31 00:00 UT -- SGP4's epoch origin (sgp4init `epoch` is days since then).
_JD_1949 = 2433281.5
# WGS84 ellipsoid (km).
_WGS84_A = 6378.137
_WGS84_F = 1.0 / 298.257223563
_WGS84_E2 = _WGS84_F * (2.0 - _WGS84_F)

CAVEATS = [
    "TESS itself is largely immune: it observes from a high lunar-resonant orbit far above LEO, so "
    "megaconstellations do not streak its frames. The contamination risk is to GROUND-BASED "
    "follow-up -- the TFOP network and wide-field surveys that confirm TESS candidates from Earth.",
    "Positions are ILLUSTRATIVE, not operational. The satellite element sets are refreshed from "
    "CelesTrak twice a day and from Space-Track once a day, and most have an epoch within the "
    "last day or two. Each set is propagated forward from its own epoch, so positions carry "
    "along-track error of many kilometres, which is arcminutes to degrees on the sky and more the "
    "further ahead the window is. They are good for roughly which objects cross this patch of sky, "
    "not for collision-grade avoidance.",
    "Every LEO payload whose computed path comes within the threshold while the target is up is "
    "listed once, at its closest approach. The path is followed second by second. Rocket stages "
    "and debris are not propagated. The target's catalog position is carried from the year 2000 to "
    "the date of the forecast, and refraction is ignored.",
    "A satellite leaves a streak only in sunlight. Each pass says whether the satellite is sunlit "
    "or in the Earth's shadow at its closest approach, with the shadow taken as a cylinder as wide "
    "as the Earth. The sky counts as dark while the Sun is more than 12 degrees below the site's "
    "horizon. How bright a streak would be is not estimated.",
]

# ---------------------------------------------------------------------------------------------
# Observatory presets. Real ground-based follow-up / survey sites; a spread of latitudes so both
# hemispheres' targets are reachable. (name, lat_deg, lon_deg_east, elevation_km).
# ---------------------------------------------------------------------------------------------
SITES: dict[str, tuple[str, float, float, float]] = {
    "kitt_peak": ("Kitt Peak, Arizona (TFOP)", 31.9583, -111.5967, 2.096),
    "paranal": ("Cerro Paranal / VLT, Chile", -24.6275, -70.4044, 2.635),
    "mauna_kea": ("Maunakea, Hawaii", 19.8207, -155.4681, 4.205),
    "la_palma": ("Roque de los Muchachos, La Palma", 28.7606, -17.8814, 2.396),
    "siding_spring": ("Siding Spring, Australia (TFOP)", -31.2733, 149.0644, 1.165),
    "sutherland": ("SAAO Sutherland, South Africa", -32.3790, 20.8110, 1.798),
    "generic_north": ("Generic mid-northern site (35N)", 35.0, 0.0, 0.5),
}
DEFAULT_SITE = "kitt_peak"

# ---------------------------------------------------------------------------------------------
# Curated exoplanet targets. Famous host stars (nearby M-dwarf / benchmark systems) plus the
# conflict-flagged ones surfaced from `exo`. Names are matched verbatim against star.canonical_name;
# any not present in the DB are silently skipped, so the list can be generous.
# ---------------------------------------------------------------------------------------------
FAMOUS_HOSTS = [
    "TRAPPIST-1", "TOI-700", "TOI-270", "LHS 475", "LTT 1445 A", "GJ 1132", "GJ 1214", "GJ 357",
    "GJ 436", "GJ 486", "GJ 667 C", "GJ 9827", "GJ 3470", "GJ 3929", "GJ 367", "GJ 806", "GJ 1252",
    "K2-18", "K2-141", "55 Cnc", "HD 209458", "HD 189733", "WASP-12", "WASP-121", "WASP-39",
    "WASP-127", "L 98-59", "TOI-561", "TOI-1338", "TOI-849", "HAT-P-11", "HD 3167", "K2-138",
    "AU Mic", "LP 890-9",
]

# ---------------------------------------------------------------------------------------------
# Exoplanet-target queries (read-only, `exo` -- ExoDossier's OWN graph, so this is just get_db).
# The targets come from the identity tables star + candidate, and a host's conflict flag comes
# from the disposition conflict corpus: the catalogs judge one of its candidates differently
# (identity/disagree.py), which is the same set /conflicts lists and /api/stats counts.
# A resolved AMBIGUOUS disposition is not that. It is the winning claim under the precedence
# policy, and on 2026-11-13 every one of them came from a TFOPWG "APC" label that the sources
# agreed on. Aggregation collapses each host to one sky point.
# ---------------------------------------------------------------------------------------------
# Every candidate row in a disposition conflict, twins included: the corpus groups twin rows under
# one identity (``eid``), and this expands each group back to the candidate rows a host holds.
_CONFLICTED_CANDIDATES_SQL = (
    _DISPO_CTE
    + """
SELECT ci.candidate_id, cf.dramatic
FROM candidate_identity ci
JOIN conflicted cf ON cf.eid = ci.eid
"""
)

_TARGETS_SQL = """
SELECT
    s.star_id,
    s.canonical_name                                  AS host,
    s.tic_id,
    s.ra_deg::float8                                  AS ra_deg,
    s.dec_deg::float8                                 AS dec_deg,
    count(*)                                          AS n_candidates,
    array_agg(c.candidate_id  ORDER BY c.canonical_name)   AS candidate_ids,
    array_agg(c.canonical_name ORDER BY c.canonical_name)  AS candidate_names,
    array_agg(c.disposition   ORDER BY c.canonical_name)   AS dispositions
FROM star s
JOIN candidate c ON c.star_id = s.star_id
WHERE s.ra_deg IS NOT NULL AND s.dec_deg IS NOT NULL
  AND ({where})
GROUP BY s.star_id, s.canonical_name, s.tic_id, s.ra_deg, s.dec_deg
"""

# Representative disposition per host: the best-known planet wins the label.
_DISP_RANK = {
    "CONFIRMED": 0, "KNOWN_PLANET": 1, "CONTROVERSIAL": 2, "CANDIDATE": 3, "AMBIGUOUS": 4,
    "FALSE_POSITIVE": 5,
}


def _reduce_target(row: dict, category: str, conflicted: Container[int] = frozenset()) -> dict:
    """One sky point per host. ``conflicted`` holds the candidate ids in the disposition conflict
    corpus; a host is flagged when it holds one, and then the representative is chosen among those
    candidates, so "view dossier" opens a page that shows the disagreement the flag reports."""
    names = row["candidate_names"]
    disps = [d or "UNKNOWN" for d in row["dispositions"]]
    ids = row["candidate_ids"]
    flagged = [i for i in range(len(ids)) if ids[i] in conflicted]
    has_conflict = bool(flagged)
    # pick the representative (planet name, disposition) by best rank, ties by name order.
    pool = flagged or range(len(names))
    best_i = min(pool, key=lambda i: (_DISP_RANK.get(disps[i], 9), names[i]))
    return {
        "candidate_id": ids[best_i],
        "candidate": names[best_i],
        "host": row["host"],
        "tic_id": str(row["tic_id"]) if row["tic_id"] is not None else None,
        "ra_deg": round(row["ra_deg"], 6),
        "dec_deg": round(row["dec_deg"], 6),
        "disposition": disps[best_i],
        "has_conflict": has_conflict,
        "n_candidates": row["n_candidates"],
        "category": category,
    }


@router.get("/targets")
def targets(
    db: Annotated[psycopg.Connection, Depends(get_db)],
    conflict_limit: Annotated[int, Query(ge=0, le=200)] = 24,
):
    """Curated exoplanet host stars with sky coordinates for the line-of-sight forecaster.

    Reads ExoDossier's OWN ``exo`` graph (star/candidate). Returns the famous benchmark systems plus
    a slice of conflict-flagged hosts, which are hosts with a candidate that the catalogs judge
    differently. The slice lists the dramatic kind first (a FALSE
    POSITIVE against a CONFIRMED or KNOWN PLANET), then the rest by host name. One row per host (a
    single sky point); ``has_conflict`` flags every host, famous or not, whose catalogs disagree on
    a candidate's disposition.
    """
    with db.cursor() as cur:
        cur.execute(_CONFLICTED_CANDIDATES_SQL)
        dramatic_of = {r["candidate_id"]: r["dramatic"] for r in cur.fetchall()}

        cur.execute(
            _TARGETS_SQL.format(where="s.canonical_name = ANY(%(names)s)"),
            {"names": FAMOUS_HOSTS},
        )
        famous_rows = cur.fetchall()

        cur.execute(
            _TARGETS_SQL.format(
                where="s.star_id IN "
                "(SELECT star_id FROM candidate WHERE candidate_id = ANY(%(conflicted)s)) "
                "AND s.canonical_name <> ALL(%(names)s)"
            ),
            {"names": FAMOUS_HOSTS, "conflicted": list(dramatic_of)},
        )
        conflict_rows = cur.fetchall()

    def dramatic_first(r: dict) -> tuple[bool, str]:
        return (not any(dramatic_of.get(i, False) for i in r["candidate_ids"]), r["host"])

    famous = sorted(
        (_reduce_target(r, "famous", dramatic_of) for r in famous_rows), key=lambda t: t["host"]
    )
    conflict = [
        _reduce_target(r, "conflict", dramatic_of)
        for r in sorted(conflict_rows, key=dramatic_first)[:conflict_limit]
    ]

    targets = famous + conflict
    with_preferred_ids(db, targets)
    return {
        "targets": targets,
        "n_famous": len(famous),
        "n_conflict": len(conflict),
        "note": "has_conflict marks a host with a candidate that the catalogs judge differently "
        "(one says planet, another says candidate), which are the disposition conflicts that "
        "/conflicts lists. Coordinates are ICRS from the exo star table.",
    }


# ---------------------------------------------------------------------------------------------
# Congestion-vs-astronomy panel. All read-only aggregates over the satellite ``oei`` DB. The
# altitude x inclination density bins (the heatmap) plus the catalog-scale headline numbers + the
# operator concentration that drives the interference story. ``_CONGESTION_SQL`` is inlined here
# (ExoDossier has no satellite congestion router of its own).
# ---------------------------------------------------------------------------------------------
# The live objects on CelesTrak's active list, shared by the panel's bins and its tracked count.
# Current positions only: the latest celestrak_gp element set per NORAD id, NOT the 9.7M-row
# spacetrack_gp_history backfill, because "where are objects now" needs the current source and
# scanning full history here cost ~15s. The celestrak_gp slice keeps every pull since July 2026,
# so it still holds the last element set of every object that has since re-entered or dropped off
# the active list. Objects with a recorded decay are left out (as in _TOP_OPERATORS_SQL), and so
# are element sets more than 30 days older than the newest one. That window is measured against
# the data, not now(), so an old copy of the database still answers.
_LIVE_ELEMENTS_CTE = """
WITH latest AS (
    SELECT DISTINCT ON (norad_id) norad_id, epoch, perigee_km, apogee_km, inclination
    FROM gp_elements
    WHERE source = 'celestrak_gp'
    ORDER BY norad_id, epoch DESC
),
latest_elements AS (
    SELECT l.norad_id, l.perigee_km, l.apogee_km, l.inclination
    FROM latest l
    WHERE l.epoch > (SELECT max(epoch) FROM latest) - interval '30 days'
      AND NOT EXISTS (
          SELECT 1 FROM satellite s
          WHERE s.norad_id = l.norad_id AND s.decay_date IS NOT NULL
      )
)
"""

_CONGESTION_SQL = _LIVE_ELEMENTS_CTE + """
SELECT
    (floor(((apogee_km + perigee_km) / 2.0) / 50.0) * 50)::int AS alt_bin_km,
    (floor(inclination / 5.0) * 5)::int AS inc_bin_deg,
    count(*) AS object_count
FROM latest_elements
WHERE inclination IS NOT NULL AND perigee_km IS NOT NULL AND apogee_km IS NOT NULL
  AND ((apogee_km + perigee_km) / 2.0) < 2000
GROUP BY 1, 2
ORDER BY 1, 2
"""

# Split by what moves the numbers. The latest-element scan and the tracked count read the whole
# celestrak_gp slice of gp_elements, which grows with every pull (12 to 15 s together on prod), and
# only an ingest changes them. The catalog total and the launch windows are cheap counts over
# satellite, and the windows roll over at midnight with no ingest at all. So only the first group
# is cached, and the second is read fresh on every request.
_TRACKED_SQL = _LIVE_ELEMENTS_CTE + """
SELECT count(*) AS tracked_with_elements FROM latest_elements
"""

_LAUNCH_WINDOWS_SQL = """
SELECT
    (SELECT count(*)                 FROM satellite) AS catalog_objects,
    (SELECT count(*) FROM satellite
        WHERE object_type = 'PAYLOAD' AND launch_date > current_date - 365) AS payloads_launched_1y,
    (SELECT count(*) FROM satellite
        WHERE object_type = 'PAYLOAD' AND launch_date > current_date - 30)  AS payloads_launched_30d
"""

# Payloads still on orbit per current owner. Without the decay filter the count included every
# payload the operator ever flew (SpaceX: ~13,000 against ~11,000 active satellites in LEO then),
# and the Follow-up tile that divides it by leo_objects read "~113% of LEO".
_TOP_OPERATORS_SQL = """
SELECT o.canonical_name AS operator, count(*) AS payloads
FROM satellite s
JOIN satellite_operator so ON so.satellite_id = s.satellite_id
    AND so.role = 'owner' AND so.valid_to IS NULL
JOIN operator o ON o.operator_id = so.operator_id
WHERE s.object_type = 'PAYLOAD' AND s.decay_date IS NULL
GROUP BY o.canonical_name
ORDER BY count(*) DESC, o.canonical_name
LIMIT 8
"""

# The ingest-driven half, cached. Past its TTL it keeps being served while one background thread
# recomputes it on its own connection, so no visitor waits on the scan except the very first
# request after the process starts, and concurrent first requests wait for that one computation.
CONGESTION_TTL_S = 1800.0


def _refresh_congestion_heavy() -> dict:
    with contextmanager(get_oei_db)() as conn:
        return _compute_congestion_heavy(conn)


_heavy = RefreshingCache("congestion", CONGESTION_TTL_S, _refresh_congestion_heavy)


@router.get("/congestion-astronomy")
def congestion_astronomy(db: Annotated[psycopg.Connection, Depends(get_oei_db)]):
    """The 'sky is getting crowded' panel: catalog-scale numbers + LEO shell density + operators.

    Frames the megaconstellation-vs-astronomy interference story from the observer's chair. Reads
    the satellite ``oei`` catalog (read-only). The altitude x inclination bins are a catalog-density
    proxy; shells roll them up into ~200 km bands. This is catalog density, not conjunction data.
    """
    heavy = _heavy.get(lambda: _compute_congestion_heavy(db))
    with db.cursor() as cur:
        cur.execute(_LAUNCH_WINDOWS_SQL)
        windows = cur.fetchone()
    return {
        "catalog_objects": windows["catalog_objects"],
        "tracked_with_elements": heavy["tracked_with_elements"],
        "leo_objects": heavy["leo_objects"],
        "payloads_launched_1y": windows["payloads_launched_1y"],
        "payloads_launched_30d": windows["payloads_launched_30d"],
        "top_operators": heavy["top_operators"],
        "shells": heavy["shells"],
        "peak_bin": heavy["peak_bin"],
        "bins": heavy["bins"],
        "caveats": CAVEATS,
        "note": "IAU Centre for the Protection of the Dark and Quiet Sky from Satellite "
        "Constellation Interference (IAU CPS) coordinates the community response to this issue.",
    }


def _compute_congestion_heavy(db: psycopg.Connection) -> dict:
    with db.cursor() as cur:
        cur.execute(_CONGESTION_SQL)
        bins = cur.fetchall()
        cur.execute(_TRACKED_SQL)
        tracked = cur.fetchone()
        cur.execute(_TOP_OPERATORS_SQL)
        top_operators = cur.fetchall()

    # Roll the 50 km bins into 200 km shells (Python -- no extra scan). Also the LEO total + peak.
    leo_objects = 0
    peak = {"alt_bin_km": None, "inc_bin_deg": None, "object_count": 0}
    shells: dict[int, int] = {}
    for b in bins:
        leo_objects += b["object_count"]
        if b["object_count"] > peak["object_count"]:
            peak = dict(b)
        band = (b["alt_bin_km"] // 200) * 200
        shells[band] = shells.get(band, 0) + b["object_count"]

    shell_rows = [
        {"alt_lo_km": lo, "alt_hi_km": lo + 200, "objects": n}
        for lo, n in sorted(shells.items())
    ]

    return {
        "tracked_with_elements": tracked["tracked_with_elements"],
        "leo_objects": leo_objects,
        "top_operators": top_operators,
        "shells": shell_rows,
        "peak_bin": peak,
        "bins": bins,
    }


# ---------------------------------------------------------------------------------------------
# The bridge: /passes. SGP4 over the LEO catalog, topocentric separation from the target sightline.
# ---------------------------------------------------------------------------------------------
# Latest element set per NORAD for LEO payloads, joined to identity for labels. LATERAL index-seeks
# per NORAD (gp_elements PK (norad_id, epoch, source)) -- bounded, ~0.7s -- never a catalog-wide
# DISTINCT ON scan. perigee_km/apogee_km are STORED generated columns. A payload with a recorded
# decay is left out: its last element set can still propagate without an SGP4 error, and it then
# showed up as a pass by an object that had re-entered long before.
_FETCH_LEO_SQL = """
WITH le AS (
    SELECT s.satellite_id, s.norad_id, s.canonical_name, g.epoch,
           g.mean_motion, g.eccentricity, g.inclination, g.ra_of_asc_node,
           g.arg_of_pericenter, g.mean_anomaly, g.bstar, g.perigee_km, g.apogee_km
    FROM satellite s
    JOIN LATERAL (
        SELECT epoch, mean_motion, eccentricity, inclination, ra_of_asc_node,
               arg_of_pericenter, mean_anomaly, bstar, perigee_km, apogee_km
        FROM gp_elements g
        WHERE g.norad_id = s.norad_id
        ORDER BY epoch DESC
        LIMIT 1
    ) g ON TRUE
    WHERE s.norad_id IS NOT NULL AND s.object_type = 'PAYLOAD' AND s.decay_date IS NULL
      AND (g.perigee_km + g.apogee_km) / 2.0 < %(maxalt)s
)
SELECT * FROM le
"""

# Cached pre-built SGP4 catalog. Element sets refresh at most every ~2h upstream, so a 30-min TTL is
# ample; rebuilding costs the ~0.7s fetch + a fast satrec build. Guarded for the threaded sync pool.
_CACHE: dict = {"built_at": 0.0, "arr": None, "meta": None, "norads": None}
_CACHE_TTL_S = 1800.0
_CACHE_LOCK = threading.Lock()
_BUILD_LOCK = threading.Lock()
# A forecast keeps one core busy for a second or more, so two at a time is the box's budget. A
# third request waits here rather than taking the rest of the site's share.
_PROPAGATE_SLOTS = threading.BoundedSemaphore(2)
# The time grid is capped by steps, not only by window and step: a 180-minute window at a
# 15-second step was 721 passes over the whole catalog; the step coarsens to stay under this.
MAX_STEPS = 241
# SGP4 holds the interpreter for the length of a call, and every other request in the process
# waits with it. Eight steps of the real catalog are about a tenth of a second, and they keep the
# memory a forecast takes to about 30 MB.
_STEPS_PER_CALL = 8
# Margins for skipping a stretch of path without following it. They were measured on orbits from
# 170 km up, with samples 120 s apart: the arc test then errs by less than 0.06 degrees, and a
# satellite that rises and sets in between is less than 0.5 degrees below the horizon at both ends.
_ARC_MARGIN_DEG = 0.5
_HORIZON_MARGIN_DEG = 1.0
# Nautical twilight has ended: time-series photometry starts about here.
DARK_SUN_ALT_DEG = -12.0
# Element sets mean something within days of their epoch; a start centuries away is a typo.
MAX_START_OFFSET = dt.timedelta(days=3650)


def _to_jd(t: dt.datetime) -> float:
    """UTC datetime -> Julian date."""
    t = t.astimezone(dt.UTC)
    frac = (t.hour * 3600 + t.minute * 60 + t.second + t.microsecond / 1e6) / 86400.0
    return t.toordinal() + 1721424.5 + frac


def _gmst_rad(jd_ut1):
    """Greenwich Mean Sidereal Time (radians) between Earth-fixed axes and TEME, for one Julian
    date or an array of them. UT1 ~ UTC."""
    d = jd_ut1 - 2451545.0
    tc = d / 36525.0
    deg = 280.46061837 + 360.98564736629 * d + 0.000387933 * tc * tc - (tc * tc * tc) / 38710000.0
    return np.radians(deg % 360.0)


def _star_direction(ra_deg: float, dec_deg: float, jd: float) -> np.ndarray:
    """Unit vector towards a star of the catalogs, on the equator and equinox of date like the SGP4
    positions. The catalogs give its place on the axes of the year 2000, and by 2026 the Earth's
    own have turned 0.38 degrees away from those (precession, IAU 1976). Used as it stood in the
    catalog, a target had one satellite in eight on its list at 1 degree that does not come so
    close, and one in ten that does was left out. Nutation and aberration, which stay out, move a
    star by less than 0.01 degrees."""
    t = (jd - 2451545.0) / 36525.0
    zeta, z, theta = (
        math.radians((a + (b + c * t) * t) * t / 3600.0)
        for a, b, c in (
            (2306.2181, 0.30188, 0.017998),
            (2306.2181, 1.09468, 0.018203),
            (2004.3109, -0.42665, -0.041833),
        )
    )
    ra, dec = math.radians(ra_deg) + zeta, math.radians(dec_deg)
    x = math.cos(theta) * math.cos(dec) * math.cos(ra) - math.sin(theta) * math.sin(dec)
    y = math.cos(dec) * math.sin(ra)
    up = math.sin(theta) * math.cos(dec) * math.cos(ra) + math.cos(theta) * math.sin(dec)
    return np.array([
        x * math.cos(z) - y * math.sin(z), x * math.sin(z) + y * math.cos(z), up,
    ])


def _sun_direction(jd: np.ndarray) -> np.ndarray:
    """Unit vectors towards the Sun, (n, 3), on the equator and equinox of date like the SGP4
    positions. The low-precision formula of the Astronomical Almanac: within 0.013 degrees of
    astropy between 1950 and 2050, where the question is only whether something is lit."""
    n = jd - 2451545.0
    anomaly = np.radians(357.528 + 0.9856003 * n)
    longitude = np.radians(
        280.460 + 0.9856474 * n + 1.915 * np.sin(anomaly) + 0.020 * np.sin(2.0 * anomaly)
    )
    tilt = np.radians(23.439 - 0.0000004 * n)
    return np.stack([
        np.cos(longitude),
        np.cos(tilt) * np.sin(longitude),
        np.sin(tilt) * np.sin(longitude),
    ], axis=-1)


def _in_sunlight(pos_km: np.ndarray, sun: np.ndarray) -> np.ndarray:
    """Whether a satellite at each inertial position is outside the Earth's shadow, taken as a
    cylinder as wide as the Earth: on the day side, or farther from the shadow's axis than that."""
    along = (pos_km * sun).sum(axis=-1)
    off_axis_sq = (pos_km * pos_km).sum(axis=-1) - along * along
    return (along > 0.0) | (off_axis_sq > _WGS84_A**2)


def _observer_ecef(lat_deg: float, lon_deg: float, elev_km: float) -> tuple[np.ndarray, np.ndarray]:
    """Observer ECEF position (km) and geodetic 'up' unit vector for a WGS84 site."""
    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)
    n = _WGS84_A / math.sqrt(1.0 - _WGS84_E2 * math.sin(lat) ** 2)
    cl, sl = math.cos(lat), math.sin(lat)
    co, so = math.cos(lon), math.sin(lon)
    pos = np.array([
        (n + elev_km) * cl * co,
        (n + elev_km) * cl * so,
        (n * (1 - _WGS84_E2) + elev_km) * sl,
    ])
    up = np.array([cl * co, cl * so, sl])
    return pos, up


def _build_satrecs(rows: list[dict]) -> tuple[SatrecArray, list[dict], np.ndarray]:
    """Build SGP4 records + parallel metadata from OMM mean elements. Bad rows are skipped."""
    satrecs: list[Satrec] = []
    meta: list[dict] = []
    for r in rows:
        try:
            epoch_days = _to_jd(r["epoch"]) - _JD_1949
            s = Satrec()
            s.sgp4init(
                WGS72, "i", int(r["norad_id"]), epoch_days,
                float(r["bstar"] or 0.0), 0.0, 0.0,
                float(r["eccentricity"]),
                math.radians(float(r["arg_of_pericenter"])),
                math.radians(float(r["inclination"])),
                math.radians(float(r["mean_anomaly"])),
                float(r["mean_motion"]) * _TWO_PI / 1440.0,
                math.radians(float(r["ra_of_asc_node"])),
            )
        except (ValueError, TypeError):
            continue
        satrecs.append(s)
        meta.append({
            "norad": int(r["norad_id"]),
            "name": r["canonical_name"],
            "satellite_id": r["satellite_id"],
            "alt_km": round((float(r["perigee_km"]) + float(r["apogee_km"])) / 2.0, 1),
            "satrec": s,  # a SatrecArray cannot be cut, so the few to follow are gathered again
        })
    norads = np.array([m["norad"] for m in meta])
    return SatrecArray(satrecs), meta, norads


def _get_catalog(db) -> tuple[SatrecArray, list[dict], np.ndarray, bool]:
    def fresh():
        return _CACHE["arr"] is not None and time.time() - _CACHE["built_at"] < _CACHE_TTL_S

    with _CACHE_LOCK:
        if fresh():
            return _CACHE["arr"], _CACHE["meta"], _CACHE["norads"], False
    # One build at a time: at TTL expiry every concurrent request used to fetch and build its
    # own copy. Whoever waits re-checks the cache, which the first builder has filled by then.
    with _BUILD_LOCK:
        with _CACHE_LOCK:
            if fresh():
                return _CACHE["arr"], _CACHE["meta"], _CACHE["norads"], False
        t0 = time.time()
        with db.cursor() as cur:
            cur.execute(_FETCH_LEO_SQL, {"maxalt": 2000})
            rows = cur.fetchall()
        arr, meta, norads = _build_satrecs(rows)
        log.info(
            "twoskies: built %d satrecs from %d rows in %.2fs",
            len(meta), len(rows), time.time() - t0,
        )
        if meta:
            # an empty catalog (no fresh elements yet at startup) is not cached: the next
            # request looks again instead of answering 503 for the whole TTL
            with _CACHE_LOCK:
                _CACHE.update(built_at=time.time(), arr=arr, meta=meta, norads=norads)
        return arr, meta, norads, True


def _parse_datetime(value: str | None) -> dt.datetime:
    if not value:
        return dt.datetime.now(dt.UTC)
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.UTC)
        parsed = parsed.astimezone(dt.UTC)
    except (ValueError, OverflowError) as exc:
        # OverflowError: a valid ISO instant at the edge of the calendar (0001-01-01+01:00)
        raise HTTPException(status_code=422, detail=f"invalid datetime: {value!r}") from exc
    now = dt.datetime.now(dt.UTC)
    if abs(parsed - now) > MAX_START_OFFSET:
        raise HTTPException(
            status_code=422,
            detail=f"datetime {value!r} is more than ten years from now; element sets are only "
            "meaningful near their epoch",
        )
    return parsed


def _time_grid(window_min: int, step_sec: int) -> tuple[int, int]:
    """(steps, step_sec) for a window: the requested step, coarsened as needed so the grid
    never exceeds MAX_STEPS points. The grid reaches the end of the window: when the step does not
    divide it, the last step is the shorter one."""
    step = step_sec
    steps = math.ceil(window_min * 60 / step) + 1
    if steps > MAX_STEPS:
        step = math.ceil(window_min * 60 / (MAX_STEPS - 1))
        steps = math.ceil(window_min * 60 / step) + 1
    return steps, step


class _Window(NamedTuple):
    """An observing window second by second, in the frame SGP4 returns positions in (TEME, taken as
    inertial). There the target stands still, and the site is carried round by the Earth."""

    jd: np.ndarray  # the day and the fraction of it, apart for SGP4's precision
    fr: np.ndarray
    site: np.ndarray  # (n, 3), km from the centre of the Earth
    up: np.ndarray  # (n, 3), the local vertical
    sun: np.ndarray  # (n, 3), towards the Sun


def _window(start: dt.datetime, seconds: int, lat: float, lon: float, elev_km: float) -> _Window:
    t = _to_jd(start)
    day = math.floor(t - 0.5) + 0.5
    fr = (t - day) + np.arange(seconds + 1) / 86400.0
    gmst = _gmst_rad(day + fr)
    cg, sg = np.cos(gmst), np.sin(gmst)

    def turned(v):  # an Earth-fixed vector as the Earth carries it round
        return np.stack([cg * v[0] - sg * v[1], sg * v[0] + cg * v[1], np.full_like(cg, v[2])], 1)

    pos, up = _observer_ecef(lat, lon, elev_km)
    return _Window(np.full(fr.size, day), fr, turned(pos), turned(up), _sun_direction(day + fr))


def _altitude_deg(direction: np.ndarray, up: np.ndarray) -> np.ndarray:
    return np.degrees(np.arcsin(np.clip((direction * up).sum(axis=-1), -1.0, 1.0)))


def _angle_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The angle between unit vectors, from their chord: exact for the small ones too."""
    return np.degrees(2.0 * np.arcsin(np.clip(np.linalg.norm(a - b, axis=-1) / 2.0, 0.0, 1.0)))


class _Approaches(NamedTuple):
    """Each satellite's closest approach to the target, one row per satellite of the catalog."""

    sep_deg: np.ndarray  # infinite when it never came near while the target was up
    second: np.ndarray  # into the window
    alt_deg: np.ndarray
    sunlit: np.ndarray


def _approaches(
    arr: SatrecArray, meta: list[dict], window: _Window, grid: np.ndarray,
    target: np.ndarray, target_up: np.ndarray, sep_deg: float,
) -> _Approaches:
    """The closest approach of every satellite whose path comes within ``sep_deg`` of the target
    while the target and the satellite are both up.

    Overhead, a satellite in a low orbit moves more than 20 degrees in 30 seconds, so the distance
    at the nearest sample says little about how close the path came: about half of the crossings
    within 5 degrees used to fall between two samples. The path between two samples is all but a
    great circle, and no point of it can be nearer to the target than half of (the two separations
    less the arc between them). The stretches that pass this test, fewer than one in a hundred,
    are propagated again second by second. A satellite can still move 0.8 degrees in one second,
    so the closest approach is taken on the line between two neighbouring seconds.
    """
    found = _Approaches(
        np.full(len(meta), np.inf), np.zeros(len(meta)), np.zeros(len(meta)),
        np.zeros(len(meta), dtype=bool),
    )

    def look(sats: SatrecArray, at: np.ndarray):
        err, pos, _vel = sats.sgp4(window.jd[at], window.fr[at])
        ok = err == 0
        pos = np.nan_to_num(pos)  # an SGP4 error leaves NaN; ``ok`` is what rules the sample out
        way = pos - window.site[at]
        way /= np.linalg.norm(way, axis=-1, keepdims=True)
        return ok, pos, way, _altitude_deg(way, window.up[at])

    for first in range(0, grid.size - 1, _STEPS_PER_CALL):
        at = grid[first : first + _STEPS_PER_CALL + 1]
        if not target_up[at[0] : at[-1] + 1].any():
            continue
        ok, _, way, alt = look(arr, at)
        sep = _angle_deg(way, target)
        nearest = (sep[:, :-1] + sep[:, 1:] - _angle_deg(way[:, :-1], way[:, 1:])) / 2.0
        seen = ok & (alt > -_HORIZON_MARGIN_DEG)
        follow = (seen[:, :-1] | seen[:, 1:]) & (
            (nearest < sep_deg + _ARC_MARGIN_DEG) | ~ok[:, :-1] | ~ok[:, 1:]
        )
        for k in range(at.size - 1):
            fine = np.arange(at[k], at[k + 1] + 1)
            who = np.nonzero(follow[:, k])[0]
            if who.size and target_up[fine].any():
                few = SatrecArray([meta[i]["satrec"] for i in who])
                _follow(found, who, look(few, fine), window, fine, target, target_up[fine])
    return found


def _follow(found: _Approaches, who, looked, window: _Window, fine, target, target_up) -> None:
    """Keep the closest approach of the satellites ``who`` over the seconds ``fine`` when it beats
    what an earlier stretch of the window gave."""
    ok, pos, way, alt = looked
    ok = ok & (alt > 0.0) & target_up
    a, b = way[:, :-1], way[:, 1:]
    line = b - a
    # How far along the line between two seconds the target is nearest. A second at which either
    # of the two was down keeps the point at the other end.
    part = ((target - a) * line).sum(axis=-1) / np.maximum((line * line).sum(axis=-1), 1e-18)
    part = np.clip(part, np.where(ok[:, :-1], 0.0, 1.0), np.where(ok[:, 1:], 1.0, 0.0))
    point = a + part[..., None] * line
    point /= np.linalg.norm(point, axis=-1, keepdims=True)
    sep = np.where(ok[:, :-1] | ok[:, 1:], _angle_deg(point, target), np.inf)
    row, col = np.arange(who.size), sep.argmin(axis=1)
    nearer = sep[row, col] < found.sep_deg[who]
    row, col, who = row[nearer], col[nearer], who[nearer]
    part = part[row, col]
    there = pos[row, col] + part[:, None] * (pos[row, col + 1] - pos[row, col])
    found.sep_deg[who] = sep[row, col]
    found.second[who] = fine[col] + part
    found.alt_deg[who] = _altitude_deg(point[row, col], window.up[fine[col]])
    found.sunlit[who] = _in_sunlight(there, window.sun[fine[col]])


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """(first, last) index of every unbroken run of true values."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], flags, [False]]).astype(np.int8)))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2], strict=True)]


@router.get("/passes")
def passes(
    db: Annotated[psycopg.Connection, Depends(get_oei_db)],
    ra: Annotated[float, Query(ge=0.0, le=360.0, description="Target right ascension, deg (ICRS)")],
    dec: Annotated[float, Query(ge=-90.0, le=90.0, description="Target declination, deg (ICRS)")],
    datetime: Annotated[str | None, Query(description="UTC ISO-8601 start; default now")] = None,
    window_min: Annotated[int, Query(ge=5, le=180, description="window length, minutes")] = 60,
    sep_deg: Annotated[float, Query(ge=0.1, le=30.0, description="threshold, deg")] = 5.0,
    site: Annotated[str, Query(description="observatory preset key")] = DEFAULT_SITE,
    lat: Annotated[float | None, Query(ge=-90.0, le=90.0, description="override, deg")] = None,
    lon: Annotated[float | None, Query(ge=-180.0, le=180.0, description="override, degE")] = None,
    elev_km: Annotated[float | None, Query(ge=-0.5, le=6.0, description="override, km")] = None,
    step_sec: Annotated[int, Query(ge=15, le=120, description="step of the search, s")] = 120,
    min_alt_deg: Annotated[float, Query(ge=0.0, le=80.0, description="target-up gate, deg")] = 20.0,
    max_results: Annotated[int, Query(ge=1, le=2000, description="cap pass list")] = 300,
):
    """Satellites whose apparent path comes within ``sep_deg`` of the target line of sight.

    SGP4-propagates the LEO-payload catalog (``oei``) over ``window_min`` from the given UTC time
    and reports every object whose path, seen from the observatory, comes closer to the target
    than the threshold *while the target is above ``min_alt_deg``* (you observe -- and are
    contaminated -- only when it is up). One row per satellite at its closest approach.
    ``step_sec`` is the step of the search and not of the answer: the stretches that may hold a
    crossing are followed second by second whatever it is, so the default is the cheapest one.

    Which of them can leave a streak is a second question, answered beside the first: ``sunlit``
    says whether the satellite is outside the Earth's shadow, ``dark`` whether the Sun is more than
    12 degrees below the site's horizon, for each pass and for the whole window. A forecast for
    daylight still lists its crossings, and says so. ILLUSTRATIVE, not operational (see caveats).
    """
    if lat is not None and lon is not None:
        site_name = "Custom site"
        s_lat, s_lon, s_elev = lat, lon, (elev_km if elev_km is not None else 0.5)
    else:
        if site not in SITES:
            raise HTTPException(
                status_code=422, detail=f"unknown site {site!r}; presets: {', '.join(SITES)}"
            )
        site_name, s_lat, s_lon, s_elev = SITES[site]
        if elev_km is not None:
            s_elev = elev_km

    start = _parse_datetime(datetime).replace(microsecond=0)
    steps, step_sec = _time_grid(window_min, step_sec)
    seconds = window_min * 60
    t_wall = time.time()

    arr, meta, norads, rebuilt = _get_catalog(db)
    if not meta:
        raise HTTPException(status_code=503, detail="no LEO element sets available to propagate")

    # The site, the target's height and the Sun's cost nothing to have at every second.
    window = _window(start, seconds, s_lat, s_lon, s_elev)
    target = _star_direction(ra, dec, _to_jd(start))
    tgt_alt = _altitude_deg(target, window.up)
    target_up = tgt_alt >= min_alt_deg
    sun_alt = _altitude_deg(window.sun, window.up)
    dark = sun_alt < DARK_SUN_ALT_DEG

    t_prop = time.time()
    with _PROPAGATE_SLOTS:
        found = _approaches(
            arr, meta, window, np.minimum(np.arange(steps) * step_sec, seconds),
            target, target_up, sep_deg,
        )
    prop_ms = (time.time() - t_prop) * 1000.0

    hit_idx = np.nonzero(found.sep_deg < sep_deg)[0]
    n_found = int(hit_idx.size)

    # Operator labels only for the hits (a small, targeted lookup -- keeps the catalog fetch lean).
    op_by_id: dict[int, str] = {}
    if n_found:
        sat_ids = [meta[i]["satellite_id"] for i in hit_idx]
        with db.cursor() as cur:
            cur.execute(
                "SELECT so.satellite_id, o.canonical_name AS operator "
                "FROM satellite_operator so JOIN operator o ON o.operator_id = so.operator_id "
                "WHERE so.role = 'owner' AND so.valid_to IS NULL AND so.satellite_id = ANY(%s)",
                (sat_ids,),
            )
            op_by_id = {r["satellite_id"]: r["operator"] for r in cur.fetchall()}

    def utc(second: int) -> str:
        return (start + dt.timedelta(seconds=second)).isoformat().replace("+00:00", "Z")

    passes_out: list[dict] = []
    tally: Counter[str] = Counter()
    for i in hit_idx:
        second = int(round(found.second[i]))
        m = meta[i]
        operator = op_by_id.get(m["satellite_id"])
        tally[operator or "Unattributed"] += 1
        passes_out.append({
            "norad": m["norad"],
            "name": m["name"],
            "operator": operator,
            "alt_km": m["alt_km"],
            "closest_sep_deg": round(float(found.sep_deg[i]), 3),
            "alt_deg": round(float(found.alt_deg[i]), 2),
            "time_utc": utc(second),
            "sunlit": bool(found.sunlit[i]),
            "dark": bool(dark[second]),
        })
    n_sunlit = sum(p["sunlit"] for p in passes_out)
    n_streaks = sum(p["sunlit"] and p["dark"] for p in passes_out)

    if n_found > max_results:
        # what can leave a streak is what the list is for, so the cap takes the others first
        passes_out.sort(key=lambda p: (not (p["sunlit"] and p["dark"]), p["closest_sep_deg"]))
        del passes_out[max_results:]
    passes_out.sort(key=lambda p: p["closest_sep_deg"])
    elapsed_ms = round((time.time() - t_wall) * 1000.0, 1)
    log.info(
        "twoskies /passes ra=%.3f dec=%.3f site=%s window=%dmin step=%ds sats=%d found=%d "
        "prop=%.0fms total=%.0fms rebuilt=%s",
        ra, dec, site, window_min, step_sec, len(meta), n_found, prop_ms, elapsed_ms, rebuilt,
    )

    operator_tally = [
        {"operator": op, "count": n} for op, n in tally.most_common()
    ]

    return {
        "target": {"ra_deg": ra, "dec_deg": dec},
        "site": {"key": None if (lat is not None and lon is not None) else site,
                 "name": site_name, "lat_deg": s_lat, "lon_deg": s_lon, "elev_km": s_elev},
        "window": {
            "start_utc": utc(0),
            "end_utc": utc(seconds),
            "window_min": window_min,
            "step_sec": step_sec,
            "steps": steps,
        },
        "sep_deg": sep_deg,
        "min_alt_deg": min_alt_deg,
        "target_visible": bool(target_up.any()),
        "target_max_alt_deg": round(float(tgt_alt.max()), 1),
        "sun_alt_deg": {
            "start": round(float(sun_alt[0]), 1),
            "middle": round(float(sun_alt[seconds // 2]), 1),
            "end": round(float(sun_alt[-1]), 1),
        },
        "dark": bool(dark.all()),
        "dark_parts": [{"start_utc": utc(a), "end_utc": utc(b)} for a, b in _runs(dark)],
        "n_considered": len(meta),
        "n_found": n_found,
        "n_sunlit": n_sunlit,
        "n_streaks": n_streaks,
        "truncated": n_found > max_results,
        "passes": passes_out,
        "operator_tally": operator_tally,
        "elapsed_ms": elapsed_ms,
        "caveats": CAVEATS,
    }
