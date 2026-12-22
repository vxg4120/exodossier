"""Which catalogued stars the Nancy Grace Roman Space Telescope has already imaged.

``cover`` refills ``star_roman`` from two things the build has at hand: every star's position, and
the outlines MAST publishes for Roman's 18 detectors (ingest/roman.py). It runs at the end of the
graph rebuild, inside its transaction, because the rebuild renumbers the stars.

"Imaged" means the star's catalog position falls inside a detector's outline in a public exposure
that has a calibrated image. It does not say the star is usable there: it may be saturated, near
an edge or masked. Positions are the catalogs' own, not moved forward to the exposure's date, so
only a star that has crossed a detector edge since then could be on the wrong side of it.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

# From the centre of detector WFI01 to the array's far corner is 0.66 deg.
REACH_DEG = 0.7

# Pointings held at a time. A year of the surveys is tens of thousands of them; all at once they
# took half a gigabyte of the server's four, in the middle of the rebuild.
AT_A_TIME = 200


def _unit(ra_deg: np.ndarray, dec_deg: np.ndarray) -> np.ndarray:
    ra, dec = np.radians(ra_deg), np.radians(dec_deg)
    return np.stack([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)], axis=-1)


def _tangent_plane(points: np.ndarray, ra0_deg: float, dec0_deg: float) -> np.ndarray:
    """Unit vectors seen from the centre of a gnomonic projection, where great circles (and so
    detector edges) are straight lines."""
    ra0, dec0 = np.radians(ra0_deg), np.radians(dec0_deg)
    centre = np.array([np.cos(dec0) * np.cos(ra0), np.cos(dec0) * np.sin(ra0), np.sin(dec0)])
    east = np.array([-np.sin(ra0), np.cos(ra0), 0.0])
    north = np.cross(centre, east)
    depth = points @ centre
    return np.stack([(points @ east) / depth, (points @ north) / depth], axis=-1)


def which(points: np.ndarray, quads: np.ndarray) -> np.ndarray:
    """For each point, the index of the convex quadrilateral it lies in (the first, should two
    overlap), or -1. Corners may run either way round the edge. points: (n, 2); quads: (m, 4, 2);
    both on one plane."""
    a = quads
    b = np.roll(quads, -1, axis=1)
    edge = b - a                                           # (m, 4, 2)
    to_point = points[:, None, None, :] - a[None]          # (n, m, 4, 2)
    side = edge[None, ..., 0] * to_point[..., 1] - edge[None, ..., 1] * to_point[..., 0]
    in_quad = (side >= 0).all(axis=-1) | (side <= 0).all(axis=-1)                   # (n, m)
    return np.where(in_quad.any(axis=1), in_quad.argmax(axis=1), -1)


def imaged(
    star_ids: np.ndarray, ra_deg: np.ndarray, dec_deg: np.ndarray, pointings: Iterable[tuple]
) -> list[tuple[int, int, int]]:
    """(star_id, pointing_id, detector) for every star inside a detector of a pointing.
    ``pointings`` holds (pointing_id, ra, dec, detectors, corners): the detector numbers and, for
    each, its four corners as ra, dec pairs."""
    stars = _unit(ra_deg, dec_deg)
    reach = np.cos(np.radians(REACH_DEG))
    hits: list[tuple[int, int, int]] = []
    for pointing_id, ra0, dec0, detectors, corners in pointings:
        near = np.flatnonzero(stars @ _unit(np.array(ra0), np.array(dec0)) > reach)
        if not near.size:
            continue
        flat = np.asarray(corners, float).reshape(-1, 2)
        quads = _tangent_plane(_unit(flat[:, 0], flat[:, 1]), ra0, dec0).reshape(-1, 4, 2)
        found = which(_tangent_plane(stars[near], ra0, dec0), quads)
        hits.extend((int(star_ids[near[i]]), pointing_id, detectors[found[i]])
                    for i in np.flatnonzero(found >= 0))
    return hits


def set_aside(conn) -> None:
    """Keep the coverage as it stands, by star name, before a rebuild empties star_roman along with
    the stars and numbers them afresh."""
    conn.execute(
        "CREATE TEMP TABLE _roman_last ON COMMIT DROP AS "
        "SELECT s.canonical_name, r.* FROM star_roman r JOIN star s USING (star_id)"
    )


def put_back(conn) -> int:
    """For a night on which ``cover`` failed: the coverage set aside, for every star that still has
    its name. Without it each page would say that Roman has imaged nothing."""
    return conn.execute(
        """
        INSERT INTO star_roman (star_id, n_exposures, first_at, last_at, exposure_s, filters,
                                programs, pointing_ids, detectors)
        SELECT s.star_id, l.n_exposures, l.first_at, l.last_at, l.exposure_s, l.filters,
               l.programs, l.pointing_ids, l.detectors
        FROM _roman_last l JOIN star s USING (canonical_name)
        ON CONFLICT DO NOTHING
        """
    ).rowcount


def cover(conn) -> dict:
    """Refill star_roman. No commit: the caller owns the transaction."""
    with conn.cursor() as cur:
        # not TRUNCATE, which would lock the API's readers out until the caller commits
        cur.execute("DELETE FROM star_roman")
        cur.execute(
            "SELECT star_id, ra_deg::float8, dec_deg::float8 FROM star "
            "WHERE ra_deg IS NOT NULL AND dec_deg IS NOT NULL ORDER BY star_id"
        )
        stars = cur.fetchall()
    if not stars:
        return {"roman_pointings": 0, "roman_stars": 0}

    star_ids, ra, dec = (np.array(column) for column in zip(*stars, strict=True))
    with conn.cursor(name="roman_outlines") as outlines:
        outlines.itersize = AT_A_TIME
        outlines.execute(
            """
            SELECT p.pointing_id, p.ra_deg, p.dec_deg,
                   array_agg(f.detector ORDER BY f.detector),
                   array_agg(f.corners ORDER BY f.detector)
            FROM roman_pointing p JOIN roman_footprint f USING (pointing_id)
            WHERE EXISTS (SELECT 1 FROM roman_exposure e
                          WHERE e.pointing_id = p.pointing_id AND e.calibrated
                            AND e.access = 'PUBLIC')
            GROUP BY p.pointing_id ORDER BY p.pointing_id
            """
        )
        hits = imaged(star_ids, ra, dec, outlines)
        pointings = outlines.rownumber
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TEMP TABLE _roman_hit (star_id BIGINT, pointing_id BIGINT, detector SMALLINT) "
            "ON COMMIT DROP"
        )
        with cur.copy("COPY _roman_hit (star_id, pointing_id, detector) FROM STDIN") as cp:
            for hit in hits:
                cp.write_row(hit)
        cur.execute("ANALYZE _roman_hit")
        cur.execute(
            """
            INSERT INTO star_roman (star_id, n_exposures, first_at, last_at, exposure_s, filters,
                                    programs, pointing_ids, detectors)
            WITH seen AS (
                SELECT h.star_id, h.pointing_id, e.program, e.program_title, e.filter,
                       e.started_at, e.exposure_s
                FROM _roman_hit h
                JOIN roman_exposure e ON e.pointing_id = h.pointing_id AND e.calibrated
                                     AND e.access = 'PUBLIC'
            ), by_program AS (
                SELECT star_id, program, max(program_title) AS title, count(*) AS n,
                       min(started_at) AS first_at, max(started_at) AS last_at,
                       array_agg(DISTINCT filter ORDER BY filter) AS filters
                FROM seen GROUP BY star_id, program
            ), listed AS (
                SELECT star_id, jsonb_agg(jsonb_build_object(
                           'program', program, 'title', title, 'n', n, 'first_at', first_at,
                           'last_at', last_at, 'filters', filters) ORDER BY n DESC, program
                       ) AS programs
                FROM by_program GROUP BY star_id
            ), placed AS (
                SELECT star_id, array_agg(pointing_id ORDER BY pointing_id) AS pointing_ids,
                       array_agg(detector ORDER BY pointing_id) AS detectors
                FROM _roman_hit GROUP BY star_id
            ), totals AS (  -- on its own: grouped with the lists, every row had to carry them
                SELECT star_id, count(*) AS n, min(started_at) AS first_at,
                       max(started_at) AS last_at, sum(exposure_s) AS exposure_s,
                       array_agg(DISTINCT filter ORDER BY filter) AS filters
                FROM seen GROUP BY star_id
            )
            SELECT t.star_id, t.n, t.first_at, t.last_at, t.exposure_s, t.filters, l.programs,
                   p.pointing_ids, p.detectors
            FROM totals t JOIN listed l USING (star_id) JOIN placed p USING (star_id)
            """
        )
        covered = cur.rowcount
        cur.execute("DROP TABLE _roman_hit")
    return {"roman_pointings": pointings, "roman_stars": covered}
