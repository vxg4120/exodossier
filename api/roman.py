"""What the Nancy Grace Roman Space Telescope has imaged of this catalog, and what it has found.

Everything here reads tables the nightly refresh fills: ``roman_exposure`` and
``roman_footprint`` (ingest/roman.py, from MAST's public list of files) and ``star_roman``
(identity/roman.py: which catalogued stars fall inside a public, calibrated exposure). Planets
Roman discovers need nothing special. They arrive with the NASA Exoplanet Archive's tables like
every other planet, and ``summary`` recognises them by the facility the Archive credits.

"Imaged" is a statement about position only; see identity/roman.py for what it does not promise.
Hosts are counted once each under the same identity guard as the rest of the site
(``api.queries._identity_cte``).
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any

import psycopg

from api import graph_stamp, share_card
from api.cache import RefreshingCache
from api.entity_head import AUTHOR_ID, target_path
from api.queries import (
    _f,
    _identity_cte,
    _identity_group,
    _resolve_candidate_id,
    orbital_origin,
    with_preferred_ids,
)

log = logging.getLogger("api.roman")

PATH = "/roman"

LAUNCHED = "2026-08-30"

# the spacecraft's own record on the sister site, which follows satellites
SPACECRAFT_PATH = "/resolver/13181526"

# The mission's own dates, from the pages named beside them, read on MILESTONES_AS_OF. A planned
# date stays planned until somebody checks that it happened and edits this list; once its day has
# passed, milestones() says so. The frames of September 14 were taken before the camera could be
# focused or guided.
MILESTONES_AS_OF = "2026-12-22"
_COMMISSIONING = "https://roman-docs.stsci.edu/roman-news-hub/roman-commissioning-datasets"
_FAQ = "https://roman-docs.stsci.edu/roman-news-hub/roman-data-access-faq"
_SCHEDULE = (
    "https://roman-docs.stsci.edu/roman-community-defined-surveys/"
    "roman-observations-in-the-first-two-years-of-science-operations"
)
_BULGE = (
    "https://roman-docs.stsci.edu/roman-community-defined-surveys/"
    "galactic-bulge-time-domain-survey"
)
MILESTONES: tuple[dict[str, Any], ...] = (
    {"start": "2026-08-30", "end": None, "done": True, "source": _COMMISSIONING,
     "title": "Launch"},
    {"start": "2026-09-14", "end": None, "done": True, "source": _COMMISSIONING,
     "title": "First test frames of the sky, out of focus"},
    {"start": "2026-12-07", "end": None, "done": True, "source": _FAQ,
     "title": "First images released to the public"},
    {"start": "2026-12-08", "end": None, "done": True, "source": _FAQ,
     "title": "Commissioning data public at MAST"},
    {"start": "2027-01-01", "end": None, "done": False, "source": _FAQ,
     "title": "Science operations begin"},
    {"start": "2027-02-12", "end": "2027-04-24", "done": False, "source": _SCHEDULE,
     "title": "First planet-hunting season in the galactic bulge"},
    {"start": "2027-08-16", "end": "2027-10-27", "done": False, "source": _SCHEDULE,
     "title": "Second bulge season"},
    {"start": "2028-02-12", "end": "2028-04-25", "done": False, "source": _SCHEDULE,
     "title": "Third bulge season"},
)

# Where the catalog and Roman overlap most, each drawn as one square panel of the page's map:
# the centre (degrees) and the half-width (arcmin) of the panel.
FIELDS: tuple[dict[str, Any], ...] = (
    # the Kepler field's own centre: RA 19h22m40s, Dec +44d30m
    {"key": "kepler", "title": "Kepler field", "ra": 290.6667, "dec": 44.5, "half": 540,
     "digits": 0, "outlines": False},
    {"key": "bulge", "title": "Galactic bulge", "ra": 267.9, "dec": -29.2, "half": 210,
     "digits": 1, "outlines": True},
)

# A confirmed planet here is one on NASA's list, like the number on the Overview: the composite
# table has a row for each. The TESS and Kepler lists call a few dozen more confirmed.
_ON_NASAS_LIST = (
    "EXISTS (SELECT 1 FROM source_assertion sa "
    "WHERE sa.candidate_id = c.candidate_id AND sa.source = 'pscomppars')"
)

# the list's filters -> what at least one of the star's candidates must be
KINDS: dict[str, str] = {
    "planets": _ON_NASAS_LIST,
    "microlensing": "c.discovery_method = 'Microlensing'",
    "candidates": "c.disposition IN ('CANDIDATE', 'AMBIGUOUS')",
    "all": "true",
}

_PUBLIC = "e.calibrated AND e.access = 'PUBLIC'"


def milestones(today: dt.date | None = None) -> list[dict[str, Any]]:
    """MILESTONES, each with ``overdue``: its day has passed, and nobody has checked yet that it
    went as planned."""
    today = today or dt.datetime.now(dt.UTC).date()
    return [
        {**m, "overdue": not m["done"] and dt.date.fromisoformat(m["end"] or m["start"]) < today}
        for m in MILESTONES
    ]


# ---- the summary ---------------------------------------------------------------------------------
def summary(db: psycopg.Connection) -> dict[str, Any]:
    """The page's numbers: exposures held, catalogued stars inside them, planets Roman found."""
    with db.cursor() as cur:
        # Without one detector outline no star has been looked for in them: the night the list came
        # and the outlines did not. The page then says that it has nothing yet, not "0 stars".
        cur.execute(
            f"""
            SELECT count(*) AS n, min(started_at) AS first_at, max(started_at) AS last_at
            FROM roman_exposure e WHERE {_PUBLIC} AND EXISTS (SELECT 1 FROM roman_footprint)
            """
        )
        exposures = cur.fetchone()
        cur.execute(
            """
            SELECT max(finished_at) AS checked_at FROM ingest_run
            WHERE source = 'mast' AND endpoint = 'roman_exposures' AND status = 'ok'
            """
        )
        checked_at = cur.fetchone()["checked_at"]

        # one row per host under the site's identity guard, imaged if any of its rows is
        cur.execute(
            f"""
            WITH {_identity_cte()},
            hosts AS (
                SELECT h.host_id, bool_or(r.star_id IS NOT NULL) AS imaged
                FROM host_identity h LEFT JOIN star_roman r USING (star_id)
                GROUP BY h.host_id
            ), planets AS (
                SELECT ci.eid, h.host_id,
                       bool_or({_ON_NASAS_LIST}) AS confirmed,
                       bool_or(c.discovery_method = 'Microlensing') AS microlensing
                FROM candidate_identity ci
                JOIN candidate c USING (candidate_id)
                JOIN host_identity h ON h.star_id = c.star_id
                GROUP BY ci.eid, h.host_id
            )
            SELECT (SELECT count(*) FROM hosts) AS stars,
                   (SELECT count(*) FROM hosts WHERE imaged) AS stars_imaged,
                   count(DISTINCT p.host_id) FILTER (WHERE p.confirmed AND h.imaged)
                       AS hosts_imaged,
                   count(*) FILTER (WHERE p.confirmed) AS planets,
                   count(*) FILTER (WHERE p.confirmed AND h.imaged) AS planets_imaged,
                   count(*) FILTER (WHERE p.microlensing) AS microlensing,
                   count(*) FILTER (WHERE p.microlensing AND h.imaged) AS microlensing_imaged
            FROM planets p JOIN hosts h USING (host_id)
            """
        )
        coverage = cur.fetchone()

        # every program behind those exposures, because the mission asks for all of them to be
        # named, by how many catalogued stars each has covered
        cur.execute(
            f"""
            WITH {_identity_cte()}
            SELECT p.program, max(p.title) AS title, count(DISTINCT h.host_id) AS stars,
                   e.exposures, e.first_at, e.last_at
            FROM star_roman r
            JOIN host_identity h USING (star_id)
            CROSS JOIN LATERAL jsonb_to_recordset(r.programs) AS p(program int, title text)
            JOIN (SELECT program, count(*) AS exposures, min(started_at) AS first_at,
                         max(started_at) AS last_at
                  FROM roman_exposure e WHERE {_PUBLIC} GROUP BY program) e USING (program)
            GROUP BY p.program, e.exposures, e.first_at, e.last_at
            ORDER BY stars DESC, p.program
            """
        )
        programs = cur.fetchall()

        cur.execute(
            f"""
            WITH {_identity_cte()}
            SELECT min(c.canonical_name) AS name, min(c.discovery_method) AS method,
                   min(c.disc_year) AS year
            FROM candidate c JOIN candidate_identity ci USING (candidate_id)
            WHERE c.disc_facility ~* '\\m(roman|ngrst)\\M'
            GROUP BY ci.eid
            ORDER BY year DESC NULLS LAST, name
            """
        )
        discoveries = cur.fetchall()

    return {
        "launched": LAUNCHED,
        "checked_at": checked_at.isoformat() if checked_at else None,
        "exposures": {
            "total": exposures["n"],
            "first_at": exposures["first_at"].isoformat() if exposures["first_at"] else None,
            "last_at": exposures["last_at"].isoformat() if exposures["last_at"] else None,
        },
        "coverage": coverage,
        "programs": [
            {**p, "first_at": p["first_at"].isoformat(), "last_at": p["last_at"].isoformat()}
            for p in programs
        ],
        "discoveries": discoveries,
        "milestones": milestones(),
        "milestones_as_of": MILESTONES_AS_OF,
        "spacecraft_url": f"{orbital_origin()}{SPACECRAFT_PATH}",
    }


# ---- the sky map ---------------------------------------------------------------------------------
def offsets(ra: float, dec: float, ra0: float, dec0: float) -> tuple[float, float] | None:
    """Arcminutes east and north of (ra0, dec0) on the tangent plane there, or None for a
    position on the far side of the sky."""
    a, d, a0, d0 = map(math.radians, (ra, dec, ra0, dec0))
    depth = math.sin(d0) * math.sin(d) + math.cos(d0) * math.cos(d) * math.cos(a - a0)
    if depth <= 0.05:
        return None
    x = math.cos(d) * math.sin(a - a0) / depth
    y = (math.cos(d0) * math.sin(d) - math.sin(d0) * math.cos(d) * math.cos(a - a0)) / depth
    return math.degrees(x) * 60, math.degrees(y) * 60


def _box(field: dict[str, Any]) -> tuple[float, float, float, float]:
    """RA and Dec limits that contain a field's panel (neither field comes near 0h or a pole)."""
    reach = field["half"] / 60 * 1.5
    wide = reach / math.cos(math.radians(abs(field["dec"]) + reach))
    return field["ra"] - wide, field["ra"] + wide, field["dec"] - reach, field["dec"] + reach


def sky(db: psycopg.Connection) -> dict[str, Any]:
    """Each field's catalogued stars at their place in the sky: ``[name, x, y, n]`` with x and y
    in arcminutes east and north of the field's centre and n public Roman exposures (0 for none),
    one dot per host. The bulge panel also carries the outlines of the detectors that looked
    there."""
    fields = []
    with db.cursor() as cur:
        for field in FIELDS:
            box = _box(field)
            cur.execute(
                f"""
                WITH {_identity_cte()}
                SELECT s.canonical_name AS name, s.ra_deg::float8 AS ra, s.dec_deg::float8 AS dec,
                       coalesce(r.n_exposures, 0) AS n
                FROM host_identity h JOIN star s USING (star_id)
                LEFT JOIN star_roman r USING (star_id)
                WHERE h.host_id = h.star_id
                  AND s.ra_deg BETWEEN %s AND %s AND s.dec_deg BETWEEN %s AND %s
                ORDER BY s.star_id
                """,
                box,
            )
            stars = []
            for r in cur.fetchall():
                at = offsets(r["ra"], r["dec"], field["ra"], field["dec"])
                if at and max(abs(at[0]), abs(at[1])) <= field["half"]:
                    stars.append([r["name"], *_rounded(at, field["digits"]), r["n"]])
            fields.append({
                "key": field["key"], "title": field["title"], "ra": field["ra"],
                "dec": field["dec"], "half": field["half"], "stars": stars,
                "imaged": sum(1 for s in stars if s[3]),
                "outlines": _outlines(cur, field, box) if field["outlines"] else [],
            })
    return {"fields": fields}


def _rounded(values, digits: int) -> list[float]:
    """Whole numbers stay whole, so thousands of them do not each carry a ".0" to the browser."""
    return [round(v, digits) if digits else round(v) for v in values]


# A detector is about 7.5 arcmin wide. One outline for each square of this many arcminutes that a
# detector's centre has been in is a third of them all, and still draws 99% of the area they cover.
OUTLINE_STEP = 4


def _outlines(cur: psycopg.Cursor, field: dict, box: tuple) -> list[list[float]]:
    """Detector corners (x1, y1 ... x4, y4 in the panel's arcminutes), thinned to one for each
    OUTLINE_STEP of sky: the small steps between exposures would draw the same detectors dozens
    of times over. They are the outlines that decide which stars count as imaged
    (identity/roman.py), which are read only near a catalogued star."""
    per_degree = 60 / OUTLINE_STEP
    cur.execute(
        f"""
        SELECT corners FROM (
            SELECT DISTINCT ON (at.east, at.north) f.pointing_id, f.detector, f.corners
            FROM roman_pointing p JOIN roman_footprint f USING (pointing_id)
            CROSS JOIN LATERAL (
                SELECT round((f.corners[1] + f.corners[3] + f.corners[5] + f.corners[7]) / 4 * %s)
                           AS east,
                       round((f.corners[2] + f.corners[4] + f.corners[6] + f.corners[8]) / 4 * %s)
                           AS north
            ) at
            WHERE p.ra_deg BETWEEN %s AND %s AND p.dec_deg BETWEEN %s AND %s
              AND EXISTS (SELECT 1 FROM roman_exposure e
                          WHERE e.pointing_id = p.pointing_id AND {_PUBLIC})
            ORDER BY at.east, at.north, f.pointing_id, f.detector
        ) one
        ORDER BY pointing_id, detector
        """,
        (per_degree * math.cos(math.radians(field["dec"])), per_degree, *box),
    )
    out = []
    for r in cur.fetchall():
        c = r["corners"]
        corners = [offsets(c[i], c[i + 1], field["ra"], field["dec"]) for i in range(0, 8, 2)]
        if all(corners) and any(max(map(abs, at)) <= field["half"] for at in corners):
            out.append(_rounded((v for at in corners for v in at), field["digits"]))
    return out


# ---- the list ------------------------------------------------------------------------------------
def targets(db: psycopg.Connection, kind: str, limit: int, offset: int) -> dict[str, Any]:
    """Catalogued stars inside public Roman exposures, most exposures first, one row per host.
    ``kind`` is a key of KINDS."""
    where = f"EXISTS (SELECT 1 FROM candidate c WHERE c.star_id = r.star_id AND ({KINDS[kind]}))"
    # a twin row of a star (host_id other than its own id) stands behind its representative
    cte = f"""
        WITH {_identity_cte()}, imaged AS (
            SELECT r.* FROM star_roman r JOIN host_identity h USING (star_id)
            WHERE h.host_id = h.star_id AND {where}
        )
    """
    with db.cursor() as cur:
        cur.execute(cte + "SELECT count(*) AS n FROM imaged")
        total = cur.fetchone()["n"]
        cur.execute(
            cte + """
            SELECT s.canonical_name AS host, r.n_exposures, r.first_at, r.last_at, r.exposure_s,
                   r.filters, jsonb_array_length(r.programs) AS n_programs,
                   (SELECT json_agg(json_build_object(
                               'candidate_id', c.candidate_id, 'name', c.canonical_name,
                               'disposition', c.disposition, 'method', c.discovery_method)
                           ORDER BY array_position(ARRAY['CONFIRMED', 'KNOWN_PLANET',
                                    'CONTROVERSIAL', 'CANDIDATE', 'AMBIGUOUS', 'FALSE_POSITIVE'],
                                    c.disposition),
                                    c.canonical_name, c.candidate_id)
                    FROM candidate c WHERE c.star_id = r.star_id) AS candidates
            FROM imaged r JOIN star s USING (star_id)
            ORDER BY r.n_exposures DESC, s.canonical_name, r.star_id
            LIMIT %s OFFSET %s
            """,
            (limit, offset),
        )
        rows = [
            {**r, "first_at": r["first_at"].isoformat(), "last_at": r["last_at"].isoformat(),
             "exposure_s": _f(r["exposure_s"])}
            for r in cur.fetchall()
        ]
    with_preferred_ids(db, [c for r in rows for c in r["candidates"]])
    return {"kind": kind, "rows": rows, "total": total, "limit": limit, "offset": offset}


# ---- one star's files ----------------------------------------------------------------------------
def exposures(
    db: psycopg.Connection, ident: str, limit: int, offset: int
) -> dict[str, Any] | None:
    """The public Roman files a target's host star falls in, newest first, each named as MAST
    names it. None when ``ident`` resolves to nothing."""
    cid = _resolve_candidate_id(db, ident)
    if cid is None:
        return None
    with db.cursor() as cur:
        cids, sids = _identity_group(cur, cid)
        cur.execute(
            "SELECT c.canonical_name AS target, s.canonical_name AS host, s.ra_deg, s.dec_deg "
            "FROM candidate c JOIN star s USING (star_id) WHERE c.candidate_id = %s", (cids[0],)
        )
        head = cur.fetchone()
        cur.execute(
            """
            SELECT e.exposure_name || '_wfi' || lpad(d.detector::text, 2, '0') || '_'
                       || lower(e.filter) AS file_set,
                   d.detector, e.filter, e.started_at, e.exposure_s, e.program,
                   e.program_title AS title, count(*) OVER () AS total
            FROM (SELECT * FROM star_roman WHERE star_id = ANY(%(sids)s)
                  ORDER BY n_exposures DESC, star_id LIMIT 1) r
            CROSS JOIN LATERAL unnest(r.pointing_ids, r.detectors) AS d(pointing_id, detector)
            JOIN roman_exposure e ON e.pointing_id = d.pointing_id AND e.calibrated
                                 AND e.access = 'PUBLIC'
            ORDER BY e.started_at DESC, e.exposure_name LIMIT %(limit)s OFFSET %(offset)s
            """,
            {"sids": sids, "limit": limit, "offset": offset},
        )
        rows = cur.fetchall()
        total = rows[0]["total"] if rows else 0
        if not rows and offset:  # past the end: the window count came with no row
            cur.execute("SELECT max(n_exposures) AS n FROM star_roman WHERE star_id = ANY(%s)",
                        (sids,))
            total = cur.fetchone()["n"] or 0
    return {
        "target": head["target"],
        "host": head["host"],
        "ra_deg": _f(head["ra_deg"]),
        "dec_deg": _f(head["dec_deg"]),
        "rows": [
            {"file_set": r["file_set"], "detector": r["detector"], "filter": r["filter"],
             "started_at": r["started_at"].isoformat(), "exposure_s": _f(r["exposure_s"]),
             "program": r["program"], "title": r["title"]}
            for r in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


# ---- the caches ----------------------------------------------------------------------------------
# Both answers change only with the nightly rebuild; a rebuild marks them stale and the next
# request starts the refresh (api/graph_stamp.py). When nobody comes, api/main.py's timer does,
# within one TTL.
TTL_S = 3600.0


def _on_own_connection(compute):
    def refresh() -> dict[str, Any]:
        from api.deps import bounded_db

        with bounded_db(statement_timeout_ms=10_000) as conn:
            return compute(conn)

    return refresh


_refresh_summary = _on_own_connection(summary)
_refresh_sky = _on_own_connection(sky)
summary_cache: RefreshingCache[dict[str, Any]] = RefreshingCache("roman", TTL_S, _refresh_summary)
sky_cache: RefreshingCache[dict[str, Any]] = RefreshingCache("roman.sky", TTL_S, _refresh_sky)
graph_stamp.graph.on_change(summary_cache.expire)
graph_stamp.graph.on_change(sky_cache.expire)


def cached_summary() -> dict[str, Any]:
    graph_stamp.graph.check()
    return summary_cache.get(_refresh_summary)


def cached_sky() -> dict[str, Any]:
    graph_stamp.graph.check()
    return sky_cache.get(_refresh_sky)


# ---- the /roman page's head and prerendered body -------------------------------------------------
def _date(iso: str) -> str:
    d = dt.date.fromisoformat(iso[:10])
    return f"{d:%B} {d.day}, {d.year}"


def _when(m: dict[str, Any]) -> str:
    when = _date(m["start"]) if m["end"] is None else f"{_date(m['start'])} to {_date(m['end'])}"
    if m["done"]:
        return when
    return f"{when} (planned{', not yet checked here' if m['overdue'] else ''})"


def page_body(data: dict[str, Any], heading: str) -> dict[str, Any]:
    """``{"heading", "blocks"}`` for api/seo.render_body: the page's numbers as sentences."""
    c, e = data["coverage"], data["exposures"]
    blocks: list[dict[str, Any]] = [{"type": "p", "text": (
        f"The Nancy Grace Roman Space Telescope launched on {_date(data['launched'])}. Its images "
        "are public as soon as they are processed, and ExoDossier checks every night which of the "
        "stars in this catalog they contain."
    )}]
    if e["total"]:
        blocks.append({"type": "p", "text": (
            f"So far {c['stars_imaged']:,} of the {c['stars']:,} stars in this catalog fall inside "
            f"at least one of {e['total']:,} public, calibrated exposures taken from "
            f"{_date(e['first_at'])} to {_date(e['last_at'])}. {c['hosts_imaged']:,} of them host "
            f"confirmed planets, {c['planets_imaged']:,} planets in all."
        )})
    found = data["discoveries"]
    if found:
        blocks.append({"type": "list", "title": "Planets discovered by Roman", "items": [
            {"href": target_path(d["name"]), "text": d["name"]} for d in found]})
    else:
        blocks.append({"type": "p", "text": (
            "No planet in the NASA Exoplanet Archive is credited to Roman yet. The first ones will "
            "appear here, with their published values and the source of each, the night after the "
            "Archive lists them."
        )})
    # dated, because the page may be read long after somebody last checked the plans
    blocks.append({"type": "list",
                   "title": f"Mission dates as of {_date(data['milestones_as_of'])}",
                   "items": [{"text": f"{m['title']}: {_when(m)}."} for m in data["milestones"]]})
    return {"heading": heading, "blocks": blocks}


def page_head(data: dict[str, Any], origin: str, title: str, description: str,
              heading: str) -> dict[str, Any]:
    """The /roman head for api/seo.render_head. Pure."""
    canonical = f"{origin}{PATH}"
    card = share_card.roman_card(data)
    image = card and {"path": f"/og{PATH}.png?v={share_card.version(card)}",
                      "alt": share_card.roman_alt(card)}
    return {
        "title": title,
        "description": description,
        "canonical_path": PATH,
        "jsonld": {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "@id": f"{canonical}#page",
            "url": canonical,
            "name": title,
            "description": description,
            "isPartOf": {"@id": f"{origin}/#website"},
            "author": {"@id": AUTHOR_ID},
            "about": {"@type": "Thing", "name": "Nancy Grace Roman Space Telescope",
                      "sameAs": "https://science.nasa.gov/mission/roman-space-telescope/"},
        },
        "body": page_body(data, heading),
        "image": image,
    }


def lookup_head(origin: str) -> dict[str, Any] | None:
    """The /roman head, or None when its numbers cannot be read (the route table's generic head
    is served instead)."""
    from api.seo import _heading, load_routes, match

    entry = match(PATH)
    if entry is None:
        return None
    try:
        data = cached_summary()
    except Exception:
        log.warning("/roman: the summary could not be read; serving the generic head",
                    exc_info=True)
        return None
    site = load_routes()["site"]["name"]
    return page_head(data, origin, entry["title"], entry["description"],
                     _heading(site, entry["title"]))
