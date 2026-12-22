"""Entity resolution for the exoplanet identity graph: deterministic first, probabilistic where it
must be. Rebuilds the derived graph (star, candidate, entity_identifier, source_assertion,
merge_log) from the raw landing tables. No commit — the caller owns the transaction.

Passes
------
1. STARS (deterministic): every distinct TIC across the TESS/Archive sources becomes a `star`,
   keyed by tic_id (`tic_exact`); Gaia DR3 / HD / HIP / host-name identifiers attach from ps/
   pscomppars (`catalog_xref`). Confirmed planets with no TIC get a host `star` keyed by hostname.
2. KOI STARS (probabilistic): each Kepler host (kepid) is coordinate-matched (astropy SkyCoord,
   <2 arcsec) to an existing TIC star and linked via `kic` (`coord_match<2arcsec`, confidence from
   the separation). A star that moved too far across the sky since Kepler's catalogue is found
   through its planets instead (`archive_filing`); the Kepler hosts that are left become new
   KIC-only stars (`koi_new_star`).
3. CANDIDATES: within each star, every planet name NASA lists is a candidate of its own, and so is
   every TOI, KOI and CTOI that nothing joins to another (`candidate_seed`). What joins them, in
   this order:
     a. NASA's own filing. ps repeats the solution of a TOI or a KOI, to the last digit, under the
        planet it belongs to (`archive_filing`), and the KOI table names the planet
        (`kepler_name`). TESS often lists a multiple of the true period, so no period would do it.
     b. The period, when it agrees to <1% (`period_match<1pct`): the KOIs and TOIs that are left,
        then the CTOIs, which anybody can report. A period matching >1 candidate is NOT merged —
        it is flagged `period_ambiguous` in merge_log (no silent guesses).
     c. The filing again, for a TOI without a period: ps repeats its epoch alone
        (`archive_filing_epoch`). It comes last because a TOI at the planet's own period is better
        evidence: ps files TOI 941.02 under TOI-941 b, which is TOI 941.01.
   Two TOI numbers, or two KOI numbers, are two signals to the catalogue that numbered them, so no
   candidate gets a second one, however alike the periods (flagged `one_per_catalog`). CTOIs are
   reports by different people and often repeat a signal; a candidate can have several.
4. PROPER NAMES: 51 Peg b is Dimidium and its star Helvetios. No table of a nightly pull says so, so
   they come from proper_names.json (`proper_name`), and only as one more identifier: nothing is
   joined by them.

Every link and every flagged non-merge writes merge_log (identity.merge is the sole writer of the
crosswalk + audit log).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import NamedTuple

from psycopg.types.json import Jsonb

from api.spellings import fold
from identity import merge
from identity.normalize import canonical_candidate_name, period_rel_diff, periods_match

logger = logging.getLogger(__name__)

COORD_TOL_ARCSEC = 2.0
# Children first, so that no row is deleted while another still points at it. No other table has a
# foreign key into these: the light-curve tables go by TOI and TIC (migration 0007).
_DERIVED_TABLES = "merge_log, source_assertion, entity_identifier, star_roman, candidate, star"
# The ids the API hands out. They count from 1 again; the ids nobody sees just go on.
_ID_SEQUENCES = ("star_star_id_seq", "candidate_candidate_id_seq")
_PLANET_LETTER = re.compile(r"\s+[a-z]$")
_PROPER_NAMES = Path(__file__).with_name("proper_names.json")


def _latest_run(conn, table: str) -> int | None:
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT max(r.ingest_run_id) FROM {table} r "
            "JOIN ingest_run i ON i.ingest_run_id = r.ingest_run_id WHERE i.status = 'ok'"
        )
        return cur.fetchone()[0]


def _runs(conn) -> dict[str, int | None]:
    return {
        t: _latest_run(conn, t)
        for t in (
            "raw_exofop_toi", "raw_exofop_ctoi", "raw_nea_toi",
            "raw_koi_cumulative", "raw_ps", "raw_pscomppars",
        )
    }


def _reset(conn) -> None:
    """Drop the derived graph so the build is idempotent (raw + ledger + dispo map are kept).

    DELETE, not TRUNCATE. The API reads these tables at any time, and TRUNCATE locks every reader
    out until the build commits: planet pages and search hung for 100 s on 2026-12-22. It also
    deadlocks with a reader that holds one table and wants the next, which fails the night or the
    visitor's page. After a DELETE readers go on seeing the previous graph until the commit. The
    rows it leaves behind are for scripts/build_graph.py to vacuum."""
    with conn.cursor() as cur:
        # Readers pass this lock. A second rebuild waits at it: its DELETE would not see the rows
        # that the first has yet to commit, and its own rows would then collide with them.
        cur.execute("LOCK TABLE star IN SHARE ROW EXCLUSIVE MODE")
        for table in _DERIVED_TABLES.split(", "):
            cur.execute(f"DELETE FROM {table}")
        for sequence in _ID_SEQUENCES:
            # Not setval, which a rolled back build would leave behind, and not ALTER TABLE, which
            # locks readers out.
            cur.execute(f"ALTER SEQUENCE {sequence} RESTART")


# --- pass 1: TIC stars --------------------------------------------------------


def _bulk_link_star(cur, inner_select: str, rule: str, params: dict) -> None:
    """Set-based crosswalk link for stars: insert identifiers, log merge_log for exactly the rows
    actually inserted (ON CONFLICT DO NOTHING + RETURNING), same no-silent-link invariant as
    merge.link but done over a whole snapshot in one statement."""
    cur.execute(
        f"""
        WITH ins AS (
            INSERT INTO entity_identifier (star_id, id_type, id_value, source, confidence)
            {inner_select}
            ON CONFLICT DO NOTHING
            RETURNING star_id, id_type, id_value, source
        )
        INSERT INTO merge_log (entity_type, surviving_id, merged_id, rule_fired, score, details)
        SELECT 'star', star_id, star_id, %(_rule)s, 1.000,
               jsonb_build_object('id_type', id_type, 'id_value', id_value, 'source', source)
        FROM ins
        """,
        {**params, "_rule": rule},
    )


def _build_tic_stars(conn, runs: dict) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TEMP TABLE _star_src (tic BIGINT, ra NUMERIC, dec NUMERIC, hostname TEXT) "
            "ON COMMIT DROP"
        )
        # Only ps/pscomppars carry a host name and reliable decimal coordinates for TIC stars.
        for table, run in (
            ("raw_exofop_ctoi", runs["raw_exofop_ctoi"]),
            ("raw_nea_toi", runs["raw_nea_toi"]),
        ):
            if run is not None:
                col = "tid" if table == "raw_nea_toi" else "tic_id"
                cur.execute(
                    f"INSERT INTO _star_src (tic, ra, dec, hostname) "
                    f"SELECT {col}, ra_deg, dec_deg, NULL FROM {table} "
                    f"WHERE ingest_run_id = %s AND {col} IS NOT NULL",
                    (run,),
                )
        if runs["raw_exofop_toi"] is not None:
            # The TOI CSV's RA/Dec are sexagesimal (landed NULL), so it contributes only the TIC.
            cur.execute(
                "INSERT INTO _star_src (tic, ra, dec, hostname) "
                "SELECT tic_id, NULL, NULL, NULL FROM raw_exofop_toi "
                "WHERE ingest_run_id = %s AND tic_id IS NOT NULL",
                (runs["raw_exofop_toi"],),
            )
        for table, run in (("raw_ps", runs["raw_ps"]), ("raw_pscomppars", runs["raw_pscomppars"])):
            if run is not None:
                cur.execute(
                    f"INSERT INTO _star_src (tic, ra, dec, hostname) "
                    f"SELECT tic_id, ra_deg, dec_deg, hostname FROM {table} "
                    f"WHERE ingest_run_id = %s AND tic_id IS NOT NULL",
                    (run,),
                )
        # One star per distinct TIC, preferring a row that carries a host name and coordinates.
        cur.execute(
            """
            INSERT INTO star (tic_id, canonical_name, ra_deg, dec_deg)
            SELECT tic, COALESCE(hostname, 'TIC ' || tic), ra, dec
            FROM (
                SELECT DISTINCT ON (tic) tic, hostname, ra, dec
                FROM _star_src
                ORDER BY tic, (hostname IS NULL), (ra IS NULL), (dec IS NULL), hostname, ra, dec
            ) s
            """
        )
        # tic identifiers, tagged by originating source system.
        for table, col, xsource in (
            ("raw_exofop_toi", "tic_id", "exofop"),
            ("raw_exofop_ctoi", "tic_id", "exofop"),
            ("raw_nea_toi", "tid", "nea"),
            ("raw_ps", "tic_id", "nea"),
            ("raw_pscomppars", "tic_id", "nea"),
        ):
            run = runs[table]
            if run is None:
                continue
            _bulk_link_star(
                cur,
                f"SELECT s.star_id, 'tic', st.tic::text, %(xsource)s, 1.00 "
                f"FROM (SELECT DISTINCT {col} AS tic FROM {table} "
                f"      WHERE ingest_run_id = %(run)s AND {col} IS NOT NULL) st "
                f"JOIN star s ON s.tic_id = st.tic",
                "tic_exact",
                {"run": run, "xsource": xsource},
            )
        # Gaia DR3 / HD / HIP / host-name crosswalk from ps + pscomppars.
        for table in ("raw_ps", "raw_pscomppars"):
            run = runs[table]
            if run is None:
                continue
            for id_type, src_col in (
                ("gaia_dr3", "gaia_id"), ("hd", "hd_name"), ("hip", "hip_name"),
                ("name", "hostname"),
            ):
                _bulk_link_star(
                    cur,
                    f"SELECT s.star_id, %(id_type)s, st.v, 'nea', 1.00 "
                    f"FROM (SELECT DISTINCT tic_id, {src_col} AS v FROM {table} "
                    f"      WHERE ingest_run_id = %(run)s AND tic_id IS NOT NULL "
                    f"        AND {src_col} IS NOT NULL AND {src_col} <> '') st "
                    f"JOIN star s ON s.tic_id = st.tic_id",
                    "catalog_xref",
                    {"run": run, "id_type": id_type},
                )


def _build_hostname_stars(conn, runs: dict) -> None:
    """Confirmed planets whose host has no TIC still deserve a star — keyed by host name."""
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TEMP TABLE _host_src (hostname TEXT, ra NUMERIC, dec NUMERIC) ON COMMIT DROP"
        )
        for table in ("raw_ps", "raw_pscomppars"):
            run = runs[table]
            if run is None:
                continue
            cur.execute(
                f"INSERT INTO _host_src (hostname, ra, dec) "
                f"SELECT hostname, ra_deg, dec_deg FROM {table} "
                f"WHERE ingest_run_id = %s AND (tic_id IS NULL) "
                f"  AND hostname IS NOT NULL AND hostname <> ''",
                (run,),
            )
        # Only hostnames with no TIC-backed star anywhere become name-only stars.
        cur.execute(
            """
            INSERT INTO star (canonical_name, ra_deg, dec_deg)
            SELECT hostname, ra, dec
            FROM (
                SELECT DISTINCT ON (hostname) hostname, ra, dec
                FROM _host_src h
                WHERE NOT EXISTS (
                    SELECT 1 FROM entity_identifier ei
                    WHERE ei.id_type = 'name' AND ei.id_value = h.hostname
                      AND ei.star_id IS NOT NULL
                )
                ORDER BY hostname, (ra IS NULL), (dec IS NULL), ra, dec
            ) s
            RETURNING star_id, canonical_name
            """
        )
        created = cur.fetchall()
    # Link the host-name identifier for each newly created name-only star.
    for star_id, hostname in created:
        merge.link(conn, "star", star_id, "name", hostname, "nea", "hostname_new_star", 1.000)


# --- pass 2: KOI stars via coordinate match -----------------------------------


def _kepler_host(planet_name: str | None) -> str | None:
    if not planet_name:
        return None
    return _PLANET_LETTER.sub("", planet_name).strip() or None


class Filing(NamedTuple):
    """The planet NASA files a TOI or a KOI under, and how we know."""

    planet: str
    rule: str
    confidence: float


# A copy of both numbers is no accident. An epoch alone is weaker: of the 21 TOIs it files, one
# (TOI 941.02) stands beside another TOI at the planet's period.
_FILED = ("archive_filing", 0.99)
_FILED_BY_EPOCH = ("archive_filing_epoch", 0.95)
_NAMED = ("kepler_name", 1.00)

# (raw table, designation, id_type, TIC number, the label ps gives the rows it copies)
_FILED_LISTS = (
    ("raw_exofop_toi", "toi", "toi", "tic_id", "TESS Project Candidate"),
    ("raw_nea_toi", "toi", "toi", "tid", "TESS Project Candidate"),
    ("raw_koi_cumulative", "kepoi_name", "koi", "NULL::bigint", "Kepler Project Candidate"),
)


def _archive_filing(conn, runs: dict) -> dict[tuple[str, str], Filing]:
    """{(id_type, designation): Filing} for every TOI and KOI that NASA files under one planet.

    The epoch must be the same number and the period the same but for rounding: a neighbour that
    catches the star's light repeats both nearly (K00932.01), and NASA lists it apart. A TOI must
    sit on the planet's TIC number too, unless ps has none for the host (TOI-2267 d)."""
    filed: dict[tuple[str, str], Filing] = {}
    if runs["raw_ps"] is None:
        return filed
    with conn.cursor() as cur:
        if runs["raw_koi_cumulative"] is not None:
            cur.execute(
                "SELECT k.kepoi_name, k.kepler_name FROM raw_koi_cumulative k "
                "WHERE k.ingest_run_id = %s AND k.kepler_name IN "
                "(SELECT pl_name FROM raw_ps WHERE ingest_run_id = %s)",
                (runs["raw_koi_cumulative"], runs["raw_ps"]),
            )
            filed.update({("koi", koi): Filing(planet, *_NAMED) for koi, planet in cur.fetchall()})
        for table, designation, id_type, tic, label in _FILED_LISTS:
            if runs[table] is None:
                continue
            cur.execute(
                f"""
                WITH listed AS (
                    SELECT {designation} AS designation, {tic} AS tic, epoch_bjd,
                           NULLIF(period_days, 0) AS period
                    FROM {table} WHERE ingest_run_id = %(run)s
                )
                SELECT l.designation, min(q.pl_name), bool_or(l.period IS NULL)
                FROM listed l
                JOIN raw_ps q ON q.ingest_run_id = %(ps)s AND starts_with(q.soltype, %(label)s)
                     AND q.epoch_bjd = l.epoch_bjd
                     AND (l.tic = q.tic_id OR l.period IS NOT NULL
                                          AND (l.tic IS NULL OR q.tic_id IS NULL))
                     AND (l.period IS NULL OR abs(q.period_days - l.period) <= 1e-6 * l.period)
                GROUP BY l.designation HAVING count(DISTINCT q.pl_name) = 1
                """,
                {"run": runs[table], "ps": runs["raw_ps"], "label": label},
            )
            for number, planet, by_epoch in cur.fetchall():
                if by_epoch:  # the other TOI list may have the period
                    filed.setdefault((id_type, number), Filing(planet, *_FILED_BY_EPOCH))
                else:
                    filed[(id_type, number)] = Filing(planet, *_FILED)
    return filed


def _planet_stars(conn, runs: dict) -> dict[str, int]:
    """planet name -> star_id, for every planet of ps and pscomppars: by the host's TIC number, or
    by its name when it has none."""
    tic_to_star, _, host_to_star = _entity_maps(conn)
    stars: dict[str, int] = {}
    with conn.cursor() as cur:
        for table in ("raw_pscomppars", "raw_ps"):
            cur.execute(
                f"SELECT DISTINCT pl_name, tic_id, hostname FROM {table} "
                "WHERE ingest_run_id = %s AND pl_name IS NOT NULL ORDER BY 1, 2, 3",
                (runs[table],))
            for planet, tic, hostname in cur.fetchall():
                star = tic_to_star.get(int(tic)) if tic is not None else host_to_star.get(hostname)
                if star is not None:
                    stars[planet] = star
    return stars


def _filed_hosts(conn, runs: dict, filed: dict, planet_star: dict) -> dict[int, tuple[int, str]]:
    """kepid -> (star_id, planet) of the planets its KOIs are filed under, when they agree on one
    star: how a Kepler host is found again after it moved out of reach of the coordinate match
    (Kepler-444 by 9.9 arcsec)."""
    homes: dict[int, dict[int, str]] = {}
    with conn.cursor() as cur:
        cur.execute("SELECT kepid, kepoi_name FROM raw_koi_cumulative "
                    "WHERE ingest_run_id = %s AND kepid IS NOT NULL ORDER BY kepoi_name DESC",
                    (runs["raw_koi_cumulative"],))
        for kepid, koi in cur.fetchall():
            planet = filed[("koi", koi)].planet if ("koi", koi) in filed else None
            if planet in planet_star:
                homes.setdefault(kepid, {})[planet_star[planet]] = planet
    return {kepid: next(iter(stars.items())) for kepid, stars in homes.items() if len(stars) == 1}


def _coord_match_koi(conn, runs: dict, tol_arcsec: float, homes: dict | None = None) -> dict:
    """Coordinate-match each Kepler host to a TIC star (<tol); else take the star of the planet its
    KOIs are filed under (``homes``, from ``_filed_hosts``); else mint a new KIC-only star."""
    homes = homes or {}
    run = runs["raw_koi_cumulative"]
    stats = {"koi_coord_matched": 0, "koi_filed": 0, "koi_new_stars": 0}
    if run is None:
        return stats
    from astropy import units as u
    from astropy.coordinates import SkyCoord

    with conn.cursor() as cur:
        cur.execute("SELECT star_id, ra_deg, dec_deg FROM star "
                    "WHERE ra_deg IS NOT NULL AND dec_deg IS NOT NULL")
        tic_rows = cur.fetchall()
        cur.execute(
            "SELECT DISTINCT ON (kepid) kepid, ra_deg, dec_deg, kepler_name "
            "FROM raw_koi_cumulative WHERE ingest_run_id = %s AND kepid IS NOT NULL "
            "ORDER BY kepid, (kepler_name IS NULL), kepoi_name",
            (run,),
        )
        koi_rows = cur.fetchall()
    if not koi_rows:
        return stats

    catalog = None
    if tic_rows:
        catalog = SkyCoord(
            ra=[float(r[1]) for r in tic_rows] * u.deg,
            dec=[float(r[2]) for r in tic_rows] * u.deg,
        )
    koi_with_coords = [r for r in koi_rows if r[1] is not None and r[2] is not None]
    idx_map, seps = {}, {}
    if catalog is not None and koi_with_coords:
        probe = SkyCoord(
            ra=[float(r[1]) for r in koi_with_coords] * u.deg,
            dec=[float(r[2]) for r in koi_with_coords] * u.deg,
        )
        nearest_idx, sep2d, _ = probe.match_to_catalog_sky(catalog)
        for i, row in enumerate(koi_with_coords):
            idx_map[row[0]] = int(nearest_idx[i])
            seps[row[0]] = float(sep2d[i].arcsec)

    for kepid, ra, dec, kepler_name in koi_rows:
        matched_star = None
        if kepid in seps and seps[kepid] < tol_arcsec:
            matched_star = tic_rows[idx_map[kepid]][0]
        if matched_star is not None:
            sep = seps[kepid]
            merge.link(
                conn, "star", matched_star, "kic", str(kepid), "nea",
                "coord_match<2arcsec", round(1.0 - sep / tol_arcsec, 3),
                confidence=round(max(0.80, 1.0 - sep / tol_arcsec), 2),
                details={"sep_arcsec": round(sep, 4), "kepid": kepid},
            )
            stats["koi_coord_matched"] += 1
        elif kepid in homes:
            star_id, planet = homes[kepid]
            rule, confidence = _FILED
            merge.link(conn, "star", star_id, "kic", str(kepid), "nea", rule, 1.000,
                       confidence=confidence, details={"kepid": kepid, "planet": planet})
            stats["koi_filed"] += 1
        else:
            name = _kepler_host(kepler_name) or f"KIC {kepid}"
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO star (canonical_name, ra_deg, dec_deg) VALUES (%s, %s, %s) "
                    "RETURNING star_id",
                    (name, ra, dec),
                )
                star_id = cur.fetchone()[0]
            merge.link(conn, "star", star_id, "kic", str(kepid), "nea", "koi_new_star", 1.000)
            stats["koi_new_stars"] += 1
    return stats


# --- pass 3: candidates -------------------------------------------------------


def _entity_maps(conn) -> tuple[dict, dict, dict]:
    """tic->star_id, kepid->star_id, hostname->star_id (only name-only hosts)."""
    tic_to_star, kic_to_star, host_to_star = {}, {}, {}
    with conn.cursor() as cur:
        cur.execute("SELECT tic_id, star_id FROM star WHERE tic_id IS NOT NULL")
        tic_to_star = {int(t): s for t, s in cur.fetchall()}
        cur.execute("SELECT id_value, star_id FROM entity_identifier "
                    "WHERE id_type = 'kic' AND star_id IS NOT NULL")
        kic_to_star = {int(v): s for v, s in cur.fetchall()}
        cur.execute(
            "SELECT ei.id_value, ei.star_id FROM entity_identifier ei "
            "JOIN star s ON s.star_id = ei.star_id "
            "WHERE ei.id_type = 'name' AND s.tic_id IS NULL AND ei.star_id IS NOT NULL"
        )
        host_to_star = {v: s for v, s in cur.fetchall()}
    return tic_to_star, kic_to_star, host_to_star


def _gather_observations(conn, runs, tic_to_star, kic_to_star, planet_star, filed) -> dict:
    """star_id -> list of observation dicts {id_type, value, xsource, period, planet_name, filed}
    (``filed``: the designation's Filing, or None)."""
    obs: dict[int, list[dict]] = {}

    def add(star_id, id_type, value, xsource, period, planet_name=None):
        if star_id is None or value is None or value == "":
            return
        obs.setdefault(star_id, []).append(
            {"id_type": id_type, "value": str(value), "xsource": xsource, "period": period,
             "planet_name": planet_name, "filed": filed.get((id_type, str(value)))}
        )

    with conn.cursor() as cur:
        # ExoFOP writes 0 for a period nobody knows, and NASA nothing. A 0 read as a period would
        # take the place of the other list's real one.
        for table, designation, tic_col, id_type, xsource in (
            ("raw_exofop_toi", "toi", "tic_id", "toi", "exofop"),
            ("raw_nea_toi", "toi", "tid", "toi", "nea"),
            ("raw_exofop_ctoi", "ctoi", "tic_id", "ctoi", "exofop"),
        ):
            cur.execute(
                f"SELECT {designation}, {tic_col}, NULLIF(period_days, 0) FROM {table} "
                f"WHERE ingest_run_id = %s AND {designation} IS NOT NULL", (runs[table],))
            for number, tic, period in cur.fetchall():
                add(tic_to_star.get(int(tic)) if tic is not None else None,
                    id_type, number, xsource, period)
        cur.execute("SELECT kepoi_name, kepid, kepler_name, period_days "
                    "FROM raw_koi_cumulative "
                    "WHERE ingest_run_id = %s AND kepoi_name IS NOT NULL",
                    (runs["raw_koi_cumulative"],))
        for kepoi, kepid, kepler_name, period in cur.fetchall():
            add(kic_to_star.get(int(kepid)) if kepid is not None else None,
                "koi", kepoi, "nea", period, planet_name=kepler_name)
        cur.execute(
            "SELECT DISTINCT ON (pl_name) pl_name, period_days "
            "FROM raw_ps WHERE ingest_run_id = %s AND pl_name IS NOT NULL "
            "ORDER BY pl_name, default_flag DESC NULLS LAST, (period_days IS NULL), period_days",
            (runs["raw_ps"],),
        )
        for pl_name, period in cur.fetchall():
            add(planet_star.get(pl_name), "name", pl_name, "nea", period, planet_name=pl_name)
        cur.execute("SELECT pl_name, period_days FROM raw_pscomppars "
                    "WHERE ingest_run_id = %s AND pl_name IS NOT NULL",
                    (runs["raw_pscomppars"],))
        for pl_name, period in cur.fetchall():
            add(planet_star.get(pl_name), "name", pl_name, "nea", period, planet_name=pl_name)

    # A designation goes to the star of the planet it is filed under: TOI 2267.02 belongs to a
    # planet of the companion of its own TIC number. Not when its star would keep nothing: that
    # star's numbers would then lead nowhere.
    for star_id, seen in list(obs.items()):
        away = [o for o in seen
                if o["filed"] and planet_star.get(o["filed"].planet, star_id) != star_id]
        if away and len(away) < len(seen):
            obs[star_id] = [o for o in seen if o not in away]
            for o in away:
                obs.setdefault(planet_star[o["filed"].planet], []).append(o)
    return obs


# The catalogues whose numbers are never two reports of one signal.
_ONE_PER_CATALOG = ("toi", "koi")
_PERIOD_TOL = 0.01


def _cluster_star(observations: list[dict]):
    """Cluster one star's observations into candidates (the module docstring gives the order).

    Returns (clusters, ambiguous). Each cluster: {"groups": {(id_type,value): group}, "periods",
    "seed_key", "join_rule": {key: rule}, "match": {key: (score, confidence)}, "apart_from"}.
    "periods" are what another period is compared with: the seed's, and the one each filed list
    gives for the planet. `ambiguous` lists (group, [seed keys of the competing clusters]) —
    periods that matched more than one existing cluster and were therefore NOT merged.
    "apart_from" lists the seed keys of the clusters a seed would have joined, had they not held a
    number of its own catalogue already.
    """
    # Collapse identical designations first (same TOI number seen by ExoFOP and the Archive).
    groups: dict[tuple, dict] = {}
    for o in observations:
        key = (o["id_type"], o["value"])
        g = groups.setdefault(
            key, {"id_type": o["id_type"], "value": o["value"], "period": None,
                  "xsources": set(), "planet_name": None, "filed": o.get("filed")}
        )
        g["xsources"].add(o["xsource"])
        if g["period"] is None and o["period"] is not None:
            g["period"] = o["period"]
        if g["planet_name"] is None and o["planet_name"]:
            g["planet_name"] = o["planet_name"]

    def turn(key: tuple) -> tuple:
        filed = groups[key]["filed"]
        if key[0] == "name":
            order = 0
        elif filed is not None and ("name", filed.planet) in groups:
            order = 4 if filed.rule == _FILED_BY_EPOCH[0] else 1
        else:
            order = 3 if key[0] == "ctoi" else 2
        return order, key[0], str(key[1])

    clusters: list[dict] = []
    ambiguous: list[tuple] = []
    for key in sorted(groups, key=turn):
        g = groups[key]
        rule, hits = None, []
        if g["filed"]:
            rule = g["filed"].rule
            hits = [c for c in clusters if ("name", g["filed"].planet) in c["groups"]]
        if not hits and key[0] != "name":  # two planet names are two planets
            rule = "period_match<1pct"
            hits = [c for c in clusters
                    if any(periods_match(p, g["period"], _PERIOD_TOL) for p in c["periods"])]
        taken = [c for c in hits if key[0] in _ONE_PER_CATALOG
                 and any(id_type == key[0] for id_type, _ in c["groups"])]
        free = [c for c in hits if c not in taken]
        if len(free) == 1:
            c = free[0]
            c["groups"][key] = g
            c["join_rule"][key] = rule
            if g["filed"] and rule == g["filed"].rule:
                c["match"][key] = (1.0, g["filed"].confidence)
                c["periods"].append(g["period"])
            else:
                off = min(period_rel_diff(p, g["period"]) for p in c["periods"] if p)
                score = round(1.0 - off / _PERIOD_TOL, 3)
                c["match"][key] = (score, max(0.80, round(score, 2)))
        else:
            if len(free) > 1:
                ambiguous.append((g, [c["seed_key"] for c in free]))
            clusters.append({
                "groups": {key: g}, "periods": [g["period"]], "seed_key": key,
                "join_rule": {key: "candidate_seed"}, "match": {key: (1.0, 1.0)},
                "apart_from": [] if free else [c["seed_key"] for c in taken],
            })
    return clusters, ambiguous


def _build_candidates(conn, runs: dict, filed: dict, planet_star: dict) -> dict:
    tic_to_star, kic_to_star, _ = _entity_maps(conn)
    obs = _gather_observations(conn, runs, tic_to_star, kic_to_star, planet_star, filed)
    stats = {"candidates": 0, "ambiguous_period_candidates": 0}
    # (candidate_id,id_type,id_value,source) -> (rule, score, confidence)
    links: dict[tuple, tuple] = {}

    with conn.cursor() as cur:
        for star_id in sorted(obs):
            clusters, ambiguous = _cluster_star(obs[star_id])
            candidate_of = {}
            for c in clusters:
                names = {"fallback": f"star {star_id}"}
                # last, so that NASA's name for the planet beats the one in the KOI table
                # ("KOI-351 h", not "Kepler-90 h")
                members = sorted(c["groups"].items(), key=lambda m: m[0][0] == "name")
                for (id_type, value), g in members:
                    if id_type == "name":
                        names["planet"] = value
                    else:
                        names[id_type] = value
                    if g["planet_name"]:
                        names["planet"] = g["planet_name"]
                cur.execute(
                    "INSERT INTO candidate (star_id, canonical_name) VALUES (%s, %s) "
                    "RETURNING candidate_id",
                    (star_id, canonical_candidate_name(names)),
                )
                cand_id = candidate_of[c["seed_key"]] = cur.fetchone()[0]
                stats["candidates"] += 1
                for key, g in members:
                    how = (c["join_rule"][key], *c["match"][key])
                    if g["planet_name"] and g["id_type"] != "name":
                        links[(cand_id, "name", g["planet_name"], "nea")] = how
                    for xsource in sorted(g["xsources"]):
                        links[(cand_id, g["id_type"], g["value"], xsource)] = how
            apart = [("period_ambiguous", g, competing) for g, competing in ambiguous]
            apart += [("one_per_catalog", c["groups"][c["seed_key"]], c["apart_from"])
                      for c in clusters if c["apart_from"]]
            stats["ambiguous_period_candidates"] += len(ambiguous)
            for rule, g, others in apart:
                merge.log_ambiguous(
                    conn, "candidate", candidate_of[(g["id_type"], g["value"])], rule,
                    # the period as a float: a Decimal is not JSON, and one such TOI would stop
                    # every rebuild
                    {"designation": f"{g['id_type']}:{g['value']}",
                     "period_days": None if g["period"] is None else float(g["period"]),
                     "competing_seed_designations": [f"{t}:{v}" for t, v in others]},
                )
    _flush_candidate_links(conn, links)
    return stats


def _flush_candidate_links(conn, links: dict) -> None:
    if not links:
        return
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TEMP TABLE _cand_links (candidate_id BIGINT, id_type TEXT, id_value TEXT, "
            "source TEXT, rule TEXT, score NUMERIC, confidence NUMERIC) ON COMMIT DROP"
        )
        with cur.copy(
            "COPY _cand_links (candidate_id, id_type, id_value, source, rule, score, confidence) "
            "FROM STDIN"
        ) as cp:
            for key, how in links.items():
                cp.write_row((*key, *how))
        cur.execute(
            """
            WITH ins AS (
                INSERT INTO entity_identifier (candidate_id, id_type, id_value, source, confidence)
                SELECT candidate_id, id_type, id_value, source, confidence FROM _cand_links
                ON CONFLICT DO NOTHING
                RETURNING candidate_id, id_type, id_value, source
            )
            INSERT INTO merge_log (entity_type, surviving_id, merged_id, rule_fired, score, details)
            SELECT 'candidate', l.candidate_id, l.candidate_id, l.rule, l.score,
                   jsonb_build_object('id_type', l.id_type, 'id_value', l.id_value,
                                      'source', l.source)
            FROM _cand_links l
            JOIN ins ON ins.candidate_id = l.candidate_id AND ins.id_type = l.id_type
                    AND ins.id_value = l.id_value AND ins.source = l.source
            """
        )
        cur.execute("DROP TABLE _cand_links")


def _as_typed(name: str) -> str:
    """The name without its accents and apostrophes. NASA's own table has it like that, and a typed
    text is read like that (api/spellings.py), so this is how Xólotl and Luyten's star are found."""
    return fold(name).replace("'", "")


def _link_proper_names(conn, named: dict[str, dict[str, list[str]]]) -> dict:
    """Give the planets and stars in ``named`` the names of their own (scripts/
    collect_proper_names.py). NASA also counts a planet by its star's name, so the planets of
    Pollux are Pollux b and so on: those are plain names, like the ones in its tables."""
    stats = {"proper_names": 0}

    def link_names(entity: str, entity_id: int, names: set[str]) -> None:
        for name in sorted(names):
            merge.link(conn, entity, entity_id, "name", name, "nea", "proper_name", 1.000)

    with conn.cursor() as cur:
        for entity, kind in (("candidate", "planets"), ("star", "stars")):
            cur.execute(
                f"SELECT DISTINCT {entity}_id, id_value FROM entity_identifier "
                f"WHERE id_type = 'name' AND source = 'nea' AND {entity}_id IS NOT NULL "
                "AND id_value = ANY(%s) ORDER BY 1, 2", (list(named[kind]),))
            for entity_id, catalog_name in cur.fetchall():
                for name in named[kind][catalog_name]:
                    stats["proper_names"] += merge.link(
                        conn, entity, entity_id, "proper_name", name, "nea", "proper_name", 1.000)
                    link_names(entity, entity_id, {_as_typed(name)} - {name})
        cur.execute(
            "SELECT DISTINCT p.candidate_id, p.id_value, s.id_value AS star "
            "FROM entity_identifier s JOIN candidate c USING (star_id) "
            "JOIN entity_identifier p ON p.candidate_id = c.candidate_id "
            " AND p.id_type = 'name' AND p.source = 'nea' "
            " AND left(p.id_value, -2) = s.id_value "
            "WHERE s.id_type = 'name' AND s.source = 'nea' AND s.id_value = ANY(%s) "
            "ORDER BY 1, 2", (list(named["stars"]),))
        for candidate_id, planet, star in cur.fetchall():
            for name in named["stars"][star]:
                link_names("candidate", candidate_id,
                           {n + planet[-2:] for n in (name, _as_typed(name))})
    return stats


def build(conn, tol_arcsec: float = COORD_TOL_ARCSEC) -> dict:
    """Full ER build (stars -> KOI coord match -> candidates). Returns pass stats. No commit."""
    runs = _runs(conn)
    _reset(conn)
    _build_tic_stars(conn, runs)
    _build_hostname_stars(conn, runs)
    filed = _archive_filing(conn, runs)
    planet_star = _planet_stars(conn, runs)
    koi_stats = _coord_match_koi(conn, runs, tol_arcsec,
                                 _filed_hosts(conn, runs, filed, planet_star))
    cand_stats = _build_candidates(conn, runs, filed, planet_star)
    name_stats = _link_proper_names(conn, json.loads(_PROPER_NAMES.read_text(encoding="utf-8")))
    return {**koi_stats, **cand_stats, **name_stats}


# Jsonb re-exported for callers/tests that build detail payloads.
__all__ = ["build", "Jsonb"]
