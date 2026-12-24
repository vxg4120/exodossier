"""The read-only query layer over the Wave-1 identity graph.

One source of truth for every question the surface asks — the FastAPI routers (``api/routers``)
and the MCP server (``mcp/server.py``) both call these functions, so the web catalog, the JSON API
and the agent tools can never disagree about what the archives say. Every function takes an open
psycopg connection with ``dict_row`` row factory and returns plain JSON-able dicts/lists.

Tables read (identity + conflict graph only): star, candidate, entity_identifier,
source_assertion, merge_log, disposition_mapping, ingest_run. Nothing here writes, and nothing
here touches the Wave-2 light-curve tables.

Conflict semantics (docs/reports/conflict_report.md, the frozen v0 report, used the same
thresholds, but it counted claims that no longer count, grouped raw rows and predates the identity
guard below, so its counts differ):
  * disposition — a candidate whose per-source dispositions map (via disposition_mapping, exact) to
    canonical values in >= 2 groups: planet (CONFIRMED or KNOWN_PLANET), CONTROVERSIAL, AMBIGUOUS,
    CANDIDATE, FALSE_POSITIVE. The "dramatic" kind pairs FALSE_POSITIVE with CONFIRMED/KNOWN.
  * numeric (period/radius/teff/rstar/…) — a cross-source disagreement: >= 2 distinct values AND
    >= 2 distinct sources, with relative spread (max-min)/max over the attribute's threshold.
    Only plain values vote. A limit, a minimum mass or a value the Archive calculated from another
    quantity (``source_assertion.qualifier``) is shown and labelled, never counted, and neither is
    a period of zero, which is how a list writes that it knows none.
  * claims that say nothing another source could contradict (a superseded table, a default
    temperature, NASA's label for one set of values) are shown and never counted either:
    identity/disagree.py lists them and holds the one copy of that rule, which every count, list,
    range and flag here selects.
  * one row per planet / per host — the graph can carry twin rows for the same object (see
    ``_identity_cte``); the corpus, counts and dossier share a guarded host/candidate key,
    so a row and the page it links to show the same disagreement.
Disagreements are surfaced, never adjudicated.
"""

from __future__ import annotations

import html
import os
import re
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import psycopg

from api.spellings import Reading, fold, readings, squash, strip_catalog_prefix
from identity.disagree import (
    NUM_RE,
    PLANET_VERDICTS,
    REFERENCE,
    TENSION_SQL,
    Claim,
    group_sql,
    groups,
    label_set_aside,
    number_set_aside,
    set_aside,
    tension,
    too_far,
)

# Canonical disposition taxonomy (mirrors the seed in db/migrations 0004, 0005 and 0009).
DISPOSITIONS = ["CONFIRMED", "KNOWN_PLANET", "CONTROVERSIAL", "CANDIDATE", "AMBIGUOUS",
                "FALSE_POSITIVE"]

# Per-attribute metadata: the star- vs candidate-level split, display unit, and the relative-spread
# threshold above which a cross-source numeric disagreement counts as a conflict. ``None`` threshold
# = shown in the who-says-what table but never flagged (e.g. epoch, where differing references are
# expected). The period, radius and teff thresholds match the ones the v0 conflict report used.
ATTRIBUTES: dict[str, dict[str, Any]] = {
    # candidate-level
    "disposition": {"level": "candidate", "unit": None, "kind": "disposition"},
    "period_days": {"level": "candidate", "unit": "days", "kind": "numeric", "threshold": 0.01},
    "planet_radius_re": {"level": "candidate", "unit": "R_earth", "kind": "numeric",
                         "threshold": 0.10},
    # Mass, orbit size, stellar mass and distance are shown and not flagged, for any planet: one
    # found by microlensing often has several published solutions that fit the same light curve,
    # their values can lie a factor of two or more apart, the composite's own pick is one of them,
    # and no rule here tells those from two sources at odds.
    "planet_mass_me": {"level": "candidate", "unit": "M_earth", "kind": "numeric",
                       "threshold": None},
    "semi_major_axis_au": {"level": "candidate", "unit": "au", "kind": "numeric",
                           "threshold": None},
    "depth_ppm": {"level": "candidate", "unit": "ppm", "kind": "numeric", "threshold": 0.10},
    "duration_hr": {"level": "candidate", "unit": "hr", "kind": "numeric", "threshold": 0.10},
    "epoch_bjd": {"level": "candidate", "unit": "BJD", "kind": "numeric", "threshold": None},
    # star-level
    "teff_k": {"level": "star", "unit": "K", "kind": "numeric", "threshold": 0.05},
    "rstar_rsun": {"level": "star", "unit": "R_sun", "kind": "numeric", "threshold": 0.10},
    "mstar_msun": {"level": "star", "unit": "M_sun", "kind": "numeric", "threshold": None},
    "logg": {"level": "star", "unit": "log10(cm/s^2)", "kind": "numeric", "threshold": 0.10},
    "distance_pc": {"level": "star", "unit": "pc", "kind": "numeric", "threshold": None},
    "parallax_mas": {"level": "star", "unit": "mas", "kind": "numeric", "threshold": 0.10},
    "tmag": {"level": "star", "unit": "mag", "kind": "numeric", "threshold": 0.05},
    "vmag": {"level": "star", "unit": "mag", "kind": "numeric", "threshold": 0.05},
}

# The browsable conflict corpus: type -> attribute + how it is counted/listed.
CONFLICT_TYPES: dict[str, dict[str, Any]] = {
    "disposition": {
        "attribute": "disposition",
        "level": "candidate",
        "label": "Disposition: is it even a planet?",
        "description": (
            "Candidates that the catalogs judge differently: a planet (confirmed or known), "
            "controversial, ambiguous, a candidate or a false positive. The dramatic kind is a "
            "false positive in one catalog and a confirmed or known planet in another."
        ),
    },
    "radius": {
        "attribute": "planet_radius_re",
        "level": "candidate",
        "unit": "R_earth",
        "threshold": 0.10,
        "label": "Planet radius (> 10% across sources)",
        "description": (
            "The same planet, its radius more than 10% apart between sources, the widest gap "
            "first. At the top are fits that went wrong in automatic catalogs. Often the gap is "
            "the star's: a transit measures the planet against its star, and the sources give the "
            "star different sizes."
        ),
    },
    "period": {
        "attribute": "period_days",
        "level": "candidate",
        "unit": "days",
        "threshold": 0.01,
        "label": "Orbital period (> 1% across sources)",
        "description": (
            "The same planet, its period more than 1% apart between sources, the widest gap first. "
            "A wrong period points a telescope at the wrong night. A row says when the longest "
            "period is a whole number of the shortest (8 times): TESS lists such a multiple when "
            "it saw too few transits to tell. Zero and negative periods do not count."
        ),
    },
    "teff": {
        "attribute": "teff_k",
        "level": "star",
        "unit": "K",
        "threshold": 0.05,
        "label": "Host Teff (> 5%, which can flip the habitable zone)",
        "description": (
            "Host stars whose effective temperature disagrees by more than 5% across catalogs. "
            "Kane 2014: a ~5% Teff error shifts the HZ boundary ~10%, so HZ membership can flip. "
            "The 5,780 K that the TESS lists fill in for a star they have no temperature for does "
            "not count."
        ),
    },
}


# ---------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------
def _num(value: str) -> Decimal | None:
    """Parse the same finite decimal grammar used by the SQL conflict queries."""
    return Decimal(value) if re.fullmatch(NUM_RE, value) else None


# Query-time identity guard; no graph rows or claims are rewritten. A unique TIC anchor
# permits the existing same-name TIC/KIC twin presentation. Two known TICs never pool, and a
# null-TIC host cannot bridge them. Without one unambiguous anchor, preserve each host row.
# This is a conservative presentation heuristic, not proof that same-name aliases are the same
# star. Other catalog identifiers/coordinates need an independently validated identity policy.
# Candidate names are scoped to that safe host group. Representatives depend on graph identity,
# not on which twin happens to carry a particular assertion, so every surface links consistently.
def _identity_cte(scope: str | None = None) -> str:
    """Shared identity relation, optionally restricted to a page's host names.

    The scoped form still inspects *every* same-name host when deciding whether a TIC anchor
    is unambiguous. It avoids sorting the entire graph for a single dossier or provenance page.
    ``scope`` is an internal assertion-level literal; IDs remain bound SQL parameters.
    """
    names = {
        "candidate_id": "SELECT lower(s.canonical_name) COLLATE \"C\" FROM star s "
                        "JOIN candidate c ON c.star_id = s.star_id "
                        "WHERE c.candidate_id = ANY(%(ids)s)",
        "star_id": "SELECT lower(canonical_name) COLLATE \"C\" FROM star "
                   "WHERE star_id = ANY(%(ids)s)",
        "search": "SELECT lower(s.canonical_name) COLLATE \"C\" FROM star s "
                  "JOIN host_matches m ON m.star_id = s.star_id",
    }
    where = (f'WHERE lower(canonical_name) COLLATE "C" IN ({names[scope]})'
             if scope is not None else "")
    return f"""
    host_anchors AS (
        SELECT star_id, tic_id,
               count(tic_id) OVER same_name AS n_tics,
               min(star_id) FILTER (WHERE tic_id IS NOT NULL) OVER same_name AS anchor_id
        FROM star
        {where}
        WINDOW same_name AS (PARTITION BY lower(canonical_name) COLLATE "C")
    ),
    host_identity AS (
        SELECT star_id,
               CASE WHEN tic_id IS NULL AND n_tics = 1 THEN anchor_id
                    ELSE star_id END AS host_id
        FROM host_anchors
    ),
    candidate_identity AS (
        SELECT c.candidate_id, h.host_id,
               min(c.candidate_id) OVER (
                   PARTITION BY h.host_id, lower(c.canonical_name) COLLATE "C"
               ) AS eid
        FROM candidate c JOIN host_identity h ON h.star_id = c.star_id
    ),
    host_targets AS (
        SELECT host_id, min(candidate_id) AS eid
        FROM candidate_identity GROUP BY host_id
    )
"""

# Every conflict eid is a stable candidate link, including host-level conflicts. Joining
# host_targets limits the browsable host corpus to groups with a candidate dossier; a star with
# no candidate anywhere in its group has no public target route and cannot produce a list row.
_IDENTITY: dict[str, dict[str, str]] = {
    "candidate_id": {
        "join": "JOIN candidate_identity ci ON ci.candidate_id = sa.candidate_id",
        "eid": "ci.eid",
    },
    "star_id": {
        "join": "JOIN host_identity hi ON hi.star_id = sa.star_id "
                "JOIN host_targets ht ON ht.host_id = hi.host_id",
        "eid": "ht.eid",
    },
}

# A page's twins use the exact identity contract as counts and dossiers. Fetching assertions
# through these IDs retains the existing (id, attribute) index path for per-source details.
_TWINS_CTE: dict[str, str] = {
    "candidate_id": """
    twins AS (
        SELECT r.candidate_id AS eid, t.candidate_id
        FROM candidate r
        JOIN host_identity rh ON rh.star_id = r.star_id
        JOIN host_identity th ON th.host_id = rh.host_id
        JOIN candidate t ON t.star_id = th.star_id
                        AND lower(t.canonical_name) COLLATE "C"
                            = lower(r.canonical_name) COLLATE "C"
        WHERE r.candidate_id = ANY(%(ids)s)
    )""",
    "star_id": """
    twins AS (
        SELECT r.star_id AS eid, t.star_id
        FROM host_identity r JOIN host_identity t ON t.host_id = r.host_id
        WHERE r.star_id = ANY(%(ids)s)
    )""",
}


# Every name the graph holds and the candidate or the star it belongs to. ``search_key`` is the
# name without case, blanks and hyphens (``api.spellings.squash``): a stored column with an index
# (db/migrations/0012), so an address is an index lookup.
_NAMES = """
    SELECT candidate_id, NULL::bigint AS star_id, 'name' AS id_type,
           canonical_name AS name, search_key
    FROM candidate
    UNION ALL
    SELECT NULL, star_id, 'name', canonical_name, search_key FROM star
    UNION ALL
    SELECT candidate_id, star_id, id_type, id_value, search_key FROM entity_identifier"""


# The kinds of identifier that are names. The others are a number or a designation of one catalog.
# A ``spelling`` is a name without its accents: it is there to be found, and no page lists it.
_NAME_KINDS = "('name', 'proper_name', 'spelling')"


def _name_label(id_type: str, value: str) -> str:
    """SQL: a name as a person reads it. The numbers are stored bare, so they get their catalog's
    word: "TOI 700.01"."""
    return f"""CASE WHEN {id_type} IN ('toi', 'ctoi', 'koi', 'tic', 'kic')
             THEN upper({id_type}) || ' ' || {value} ELSE {value} END"""


# A text that names a system is tried with the letter of each planet it can have, and in a name
# that letter stands by itself: "Kepler-90 h". Without this, KOI and a t were the star Koit.
_HAS_LETTER = "n.name LIKE '%% _'"


def like_escape(text: str) -> str:
    """Escape LIKE metacharacters so "%" or "_" in a search means those characters, not
    "everything"; the queries use the default backslash escape."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def ascii_int(token: str) -> int | None:
    """The integer a token spells in ASCII digits, or None. str.isdigit() is true for "²" and
    "①", which int() rejects with a ValueError that surfaced as a 500."""
    return int(token) if re.fullmatch(r"[0-9]{1,18}", token) else None


# A list writes an unknown period as 0, and no orbit takes less than no time: neither is a value
# that another source could contradict. Compared as text, because the planner may run a cast before
# the test beside this one that keeps words out of it.
_NO_ZERO_PERIOD = "(%(attr)s <> 'period_days' OR sa.value ~ '^[0-9.]*[1-9]')"


def _numeric_conflict_cte(attr_level: str, with_tension: bool = False) -> str:
    """CTE ``conflicted(eid, mn, mx, spread, n_sources)`` for a numeric attribute, on request with
    the columns of ``TENSION_SQL`` as well, which a count has no use for.

    ``attr_level`` is a trusted internal literal ('candidate_id' or 'star_id'), never user input.
    Claims group on the guarded identity (see ``_IDENTITY``); ``eid`` is the stable
    candidate link for that planet or host group. A conflict requires >= 2 distinct values from
    >= 2 distinct sources and references, relative spread over the caller's threshold.
    """
    ident = _IDENTITY[attr_level]
    arrays, tension_of, tension_join = (
        """, array_agg(v) AS vs, array_agg(up) AS ups, array_agg(down) AS downs,
               array_agg(reference) AS refs""",
        ", t.*", f"LEFT JOIN LATERAL ({TENSION_SQL}) t ON true",
    ) if with_tension else ("", "", "")
    # Filter attribute before applying numeric regex/casts. This boundary also prevents the
    # planner from evaluating regex across unrelated claims after the computed-identity join.
    return f"""
    WITH {_identity_cte()}, attribute_claims AS MATERIALIZED (
        SELECT {attr_level}, value, err_plus AS up, err_minus AS down, source,
               {REFERENCE} AS reference
        FROM source_assertion sa
        WHERE attribute = %(attr)s AND qualifier IS NULL AND ({number_set_aside()}) IS NULL
    ),
    vals AS (
        SELECT {ident['eid']} AS eid, (sa.value)::numeric AS v, sa.up, sa.down, sa.source,
               sa.reference
        FROM attribute_claims sa
        {ident['join']}
        WHERE sa.value ~ %(numre)s AND {_NO_ZERO_PERIOD}
    ),
    agg AS (
        SELECT eid, min(v) AS mn, max(v) AS mx,
               count(DISTINCT v) AS n_values, count(DISTINCT source) AS n_sources,
               min(reference COLLATE "C") < max(reference COLLATE "C") AS more_than_one_reference
               {arrays}
        FROM vals GROUP BY eid
    ),
    conflicted AS MATERIALIZED (
        SELECT eid, mn, mx, n_sources, (mx - mn) / mx AS spread{tension_of}
        FROM agg {tension_join}
        WHERE n_values >= 2 AND n_sources >= 2 AND more_than_one_reference AND mx > 0
          AND mx - mn > mx * %(threshold)s::numeric
    )
    """


_DISPO_CTE = f"""
    WITH {_identity_cte()}, claimed AS (
        SELECT DISTINCT {_IDENTITY['candidate_id']['eid']} AS eid, sa.source,
               dm.canonical_disposition AS canon
        FROM source_assertion sa
        {_IDENTITY['candidate_id']['join']}
        JOIN disposition_mapping dm
          ON dm.source = sa.source AND dm.source_value = sa.value
        WHERE sa.attribute = 'disposition'
    ),
    dispo AS (
        SELECT eid, canon, {label_set_aside('source', 'canon', 'eid')} AS set_aside FROM claimed
    ),
    conflicted AS MATERIALIZED (
        SELECT eid,
               array_agg(DISTINCT canon ORDER BY canon) AS dispositions,
               (bool_or(canon = 'FALSE_POSITIVE')
                AND bool_or(canon IN ('CONFIRMED', 'KNOWN_PLANET'))) AS dramatic
        FROM dispo
        WHERE set_aside IS NULL
        GROUP BY eid
        HAVING count(DISTINCT {group_sql('canon')}) >= 2
    )
"""


# ---------------------------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------------------------
def catalog_stats(db: psycopg.Connection) -> dict[str, Any]:
    """Graph totals, cross-source conflict counts, and the ingestion ledger."""
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT
                (SELECT count(*) FROM star) AS stars,
                (SELECT count(*) FROM candidate) AS candidates,
                (SELECT count(*) FROM entity_identifier) AS identifiers,
                (SELECT count(*) FROM source_assertion) AS source_assertions,
                (SELECT count(*) FROM merge_log) AS merge_events
            """
        )
        totals = cur.fetchone()

        # Both disposition counts come out of one pass over the ``conflicted`` set; the identity
        # relation underneath it is the expensive part, so it is built once here, not twice.
        cur.execute(
            _DISPO_CTE
            + "SELECT count(*) AS n, count(*) FILTER (WHERE dramatic) AS dramatic FROM conflicted"
        )
        dispo = cur.fetchone()
        conflicts = {
            "disposition": dispo["n"],
            "disposition_dramatic": dispo["dramatic"],
            "radius": count_numeric_conflicts(db, "radius"),
            "period": count_numeric_conflicts(db, "period"),
            "teff": count_numeric_conflicts(db, "teff"),
        }

        # Last run per catalog endpoint, plus the last pull that actually landed rows: the 24h
        # freshness gate ledgers a ``skipped_fresh`` row on every run inside the window, so the
        # latest row alone can hide when the catalog was last pulled. Scope to the pulls that feed
        # the graph ('exofop', 'nea', and MAST's Roman lists); the same ledger also carries the
        # Wave-2 per-target MAST fetches (source 'mast'), which are not part of this surface and
        # would flood the response.
        cur.execute(
            r"""
            SELECT DISTINCT ON (ir.source, ir.endpoint)
                ir.source, ir.endpoint, ir.status, ir.rows_ingested, ir.bytes_downloaded,
                ir.finished_at,
                ok.finished_at AS last_ok_at, ok.rows_ingested AS last_ok_rows
            FROM ingest_run ir
            LEFT JOIN LATERAL (
                SELECT finished_at, rows_ingested
                FROM ingest_run
                WHERE source = ir.source AND endpoint = ir.endpoint AND status = 'ok'
                ORDER BY started_at DESC NULLS LAST
                LIMIT 1
            ) ok ON true
            WHERE ir.source IN ('exofop', 'nea')
               OR (ir.source = 'mast' AND ir.endpoint LIKE 'roman\_%%')
            ORDER BY ir.source, ir.endpoint, ir.started_at DESC NULLS LAST
            """
        )
        ingest_runs = cur.fetchall()

    return {
        "stars": totals["stars"],
        "candidates": totals["candidates"],
        "identifiers": totals["identifiers"],
        "source_assertions": totals["source_assertions"],
        "merge_events": totals["merge_events"],
        "conflicts": conflicts,
        "ingest_runs": [_iso_row(r) for r in ingest_runs],
    }


def count_disposition_conflicts(db: psycopg.Connection, dramatic_only: bool = False) -> int:
    where = "WHERE dramatic" if dramatic_only else ""
    with db.cursor() as cur:
        cur.execute(_DISPO_CTE + f"SELECT count(*) AS n FROM conflicted {where}")
        return cur.fetchone()["n"]


def count_numeric_conflicts(db: psycopg.Connection, ctype: str) -> int:
    spec = CONFLICT_TYPES[ctype]
    level = "candidate_id" if spec["level"] == "candidate" else "star_id"
    with db.cursor() as cur:
        cur.execute(
            _numeric_conflict_cte(level) + "SELECT count(*) AS n FROM conflicted",
            {"attr": spec["attribute"], "numre": NUM_RE, "threshold": spec["threshold"]},
        )
        return cur.fetchone()["n"]


# ---------------------------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------------------------
# How a name can match what was typed, best first. A planet's own name comes before its star's.
_EXACT, _READ_AS, _BEGINS, _CONTAINS, _CONTAINS_KEY = 0, 2, 4, 5, 6


def search_targets(db: psycopg.Connection, q: str, limit: int = 50) -> list[dict[str, Any]]:
    """The planets that a TIC / TOI / CTOI / KOI number, a planet's name or a star's name finds,
    one row per planet, so every row has a page of its own to link to.

    First what the text means exactly, in any of its spellings (``api.spellings.readings``, the
    list the resolver goes down). Then the names that begin with it, those that contain it, and
    those that contain it but for blanks and hyphens. Among equals the planets come before what
    is not one, or not yet, and then the names decide. A host match (star name or a star-level
    identifier like a TIC) expands to every candidate of its guarded host group.

    ``found_as`` is the name or number that was found, when the row does not show it anyway:
    whoever types Poltergeist gets a row that says PSR B1257+12 c. ``found_as_host`` says that it
    is the star's: Pollux is not the name of its planet.
    """
    meanings = readings(q)
    if not meanings:
        return []
    text = strip_catalog_prefix(fold(q))
    key = like_escape(squash(text))
    number = next((r for r in meanings if r.id_type), None)
    params = {
        "texts": sorted({r.text.lower() for r in meanings if r.text}),
        "keys": sorted({r.keys[0] for r in meanings if not r.id_type and len(r.keys) == 1}),
        "planets": sorted({k for r in meanings if not r.id_type and len(r.keys) > 1
                           for k in r.keys}),
        "id_type": number.id_type if number else None,
        "numbers": list(number.keys) if number else [],
        "text": text.lower(),
        "limit": 2 * limit,  # a planet that the graph holds twice takes two rows
    }
    read_as = f"""(n.search_key = ANY(%(keys)s)
                  OR n.search_key = ANY(%(planets)s) AND {_HAS_LETTER}
                  OR n.id_type = %(id_type)s AND n.search_key = ANY(%(numbers)s))"""
    sql = f"""
    WITH named AS MATERIALIZED (
        SELECT candidate_id, star_id, {_name_label('id_type', 'name')} AS label,
               CASE WHEN {read_as}
                    THEN CASE WHEN lower(name) = ANY(%(texts)s) THEN {_EXACT} ELSE {_READ_AS} END
                         + (star_id IS NOT NULL)::int
                    ELSE CASE strpos(lower(name), %(text)s)
                         WHEN 1 THEN {_BEGINS} WHEN 0 THEN {_CONTAINS_KEY} ELSE {_CONTAINS} END
               END AS rank,
               id_type = 'proper_name' AS own  -- Göktürk, and not the Gokturk beside it
        FROM ({_NAMES}) n
        WHERE n.search_key LIKE %(like)s OR {read_as}
    ),
    host_matches AS (
        SELECT DISTINCT ON (star_id) star_id, rank, own, label
        FROM named WHERE star_id IS NOT NULL ORDER BY star_id, rank, own DESC, label
    ),
    {_identity_cte('search')},
    matches AS (
        SELECT candidate_id AS cid, rank, own, label, false AS of_host
        FROM named WHERE candidate_id IS NOT NULL
        UNION ALL
        -- Host matches expand through the same guard as exact lookup, including aliases
        -- without candidates; an ambiguous null-TIC alias cannot borrow foreign candidates.
        SELECT c.candidate_id AS cid, m.rank, m.own, m.label, true
        FROM host_matches m
        JOIN host_identity r ON r.star_id = m.star_id
        JOIN host_identity t ON t.host_id = r.host_id
        JOIN candidate c ON c.star_id = t.star_id
    ),
    best AS (
        SELECT DISTINCT ON (cid) * FROM matches ORDER BY cid, rank, own DESC, label
    )
    SELECT b.cid, b.rank, b.label, b.of_host
    FROM best b JOIN candidate c ON c.candidate_id = b.cid
    ORDER BY b.rank, c.disposition IN {PLANET_VERDICTS} DESC NULLS LAST, c.canonical_name,
             c.candidate_id
    LIMIT %(limit)s
    """
    with db.cursor() as cur:
        # An index finds the names that begin with the text. When they fill the list, as they do
        # for a text as short as "1", nothing else has to be looked at.
        for like in (f"{key}%", f"%{key}%"):
            cur.execute(sql, params | {"like": like})
            hits = cur.fetchall()
            if len(hits) == params["limit"] and hits[-1]["rank"] <= _BEGINS:
                break
    rows = planets_of(db, [h["cid"] for h in hits])
    planets: dict[int, tuple[dict[str, Any], str | None, bool]] = {}  # in the order of the hits
    for h in hits:
        p = rows[h["cid"]]
        shown = h["label"] in (p["name"], p["host"], f"TIC {p['tic_id']}")
        planets.setdefault(p["eid"], (p, None if shown else h["label"], h["of_host"] and not shown))
    return [
        {
            "candidate_id": p["eid"],
            "target": p["name"],
            "host": p["host"],
            "tic_id": str(p["tic_id"]) if p["tic_id"] is not None else None,
            "disposition": p["disposition"],
            "preferred_id": p["preferred_id"],
            "found_as": found_as,
            "found_as_host": of_host,
        }
        for p, found_as, of_host in list(planets.values())[:limit]
    ]


# ---------------------------------------------------------------------------------------------
# target (the money endpoint) — identity + full crosswalk + who-says-what + conflict flags
# ---------------------------------------------------------------------------------------------
def _resolve_candidate_id(db: psycopg.Connection, ident: str) -> int | None:
    """Resolve a path token to a candidate_id.

    Order: exact candidate_id (integer), then what the token can mean, best reading first
    (``api.spellings.readings``: as typed, then in the spellings of the catalogs). The integer is
    only ever the bare token: "TIC 4351" is a star's number, and never row 4351.
    """
    with db.cursor() as cur:
        as_id = ascii_int(ident.strip())
        if as_id is not None:
            cur.execute("SELECT candidate_id FROM candidate WHERE candidate_id = %s", (as_id,))
            row = cur.fetchone()
            if row:
                return row["candidate_id"]
        for reading in readings(ident):
            cid = _candidate_read_as(cur, reading)
            if cid is not None:
                return cid
    return None


def _candidate_read_as(cur: psycopg.Cursor, reading: Reading) -> int | None:
    """The candidate whose own name or number ``reading`` is, or the first candidate of the host
    it names (star name or star-level identifier). The lowest candidate_id wins."""
    cur.execute(
        f"""
        SELECT candidate_id, star_id FROM ({_NAMES}) n
        WHERE n.search_key = ANY(%(keys)s)
          AND (%(text)s::text IS NULL OR lower(n.name) = lower(%(text)s))
          AND (%(id_type)s::text IS NULL OR n.id_type = %(id_type)s)
          AND (NOT %(planets)s OR {_HAS_LETTER})
        ORDER BY n.search_key, candidate_id
        """,
        {"keys": list(reading.keys), "text": reading.text, "id_type": reading.id_type,
         "planets": len(reading.keys) > 1 and not reading.id_type},
    )
    rows = cur.fetchall()
    if not rows or rows[0]["candidate_id"] is not None:  # NULLs sort last
        return rows[0]["candidate_id"] if rows else None
    # Match hosts before looking for a candidate: an identifier can belong to a pooled
    # alias with no candidates of its own. Expansion must use the same guarded host group.
    cur.execute(
        f"""
        WITH {_identity_cte('star_id')}
        SELECT c.candidate_id
        FROM host_identity r
        JOIN host_identity t ON t.host_id = r.host_id
        JOIN candidate c ON c.star_id = t.star_id
        WHERE r.star_id = ANY(%(ids)s)
        ORDER BY c.candidate_id LIMIT 1
        """,
        {"ids": [r["star_id"] for r in rows]},
    )
    row = cur.fetchone()
    return row["candidate_id"] if row else None


def _identity_group(cur: psycopg.Cursor, cid: int) -> tuple[list[int], list[int]]:
    """Candidate and host twins under the shared guard, ordered by stable graph ID."""
    cur.execute(
        f"""
        WITH {_identity_cte('candidate_id')}
        SELECT ARRAY(
                   SELECT t.candidate_id FROM candidate_identity t
                   WHERE t.eid = r.eid ORDER BY t.candidate_id
               ) AS cids,
               ARRAY(
                   SELECT h.star_id FROM host_identity h
                   WHERE h.host_id = r.host_id ORDER BY h.star_id
               ) AS sids
        FROM candidate_identity r WHERE r.candidate_id = %(cid)s
        """,
        {"cid": cid, "ids": [cid]},
    )
    group = cur.fetchone()
    return group["cids"], group["sids"]


def resolve_target(db: psycopg.Connection, ident: str | int) -> dict[str, Any] | None:
    """Full target dossier: canonical identity, complete crosswalk, the who-says-what table
    (every source_assertion grouped by attribute) with per-attribute conflict flags, and the
    resolved/canonical value where the graph has one. Returns None when nothing resolves.

    One dossier per planet: whichever twin ``ident`` lands on, the canonical row is the
    representative's and the crosswalk, claims and siblings pool over the whole identity group —
    exactly what the conflict corpus pooled into the row that links here."""
    cid = _resolve_candidate_id(db, str(ident))
    if cid is None:
        return None

    with db.cursor() as cur:
        cids, sids = _identity_group(cur, cid)
        cur.execute(
            f"""
            SELECT c.candidate_id, c.canonical_name, c.disposition, c.period_days,
                   c.planet_radius_re, c.planet_mass_me, c.semi_major_axis_au, c.star_id,
                   c.discovery_method, c.disc_year, c.disc_facility, c.qualifiers,
                   s.canonical_name AS host, s.tic_id, s.ra_deg, s.dec_deg,
                   s.teff_k, s.logg, s.rstar_rsun, s.mstar_msun, s.distance_pc,
                   s.qualifiers AS star_qualifiers,
                   {_own_host_sql('%(sids)s', 'c.canonical_name')} AS own_host
            FROM candidate c JOIN star s ON s.star_id = c.star_id
            WHERE c.candidate_id = %(cid)s
            """,
            {"cid": cids[0], "sids": sids},
        )
        c = _with_own_host(cur.fetchone(), "star_qualifiers")

        # full crosswalk: candidate-owned + star-owned identifiers, once per identifier
        cur.execute(
            """
            SELECT id_type, id_value, source, max(confidence) AS confidence,
                   CASE WHEN candidate_id IS NOT NULL THEN 'candidate' ELSE 'star' END AS owner
            FROM entity_identifier
            WHERE (candidate_id = ANY(%(cids)s) OR star_id = ANY(%(sids)s))
              AND id_type <> 'spelling'
            GROUP BY 1, 2, 3, 5
            ORDER BY owner, id_type, source, id_value
            """,
            {"cids": cids, "sids": sids},
        )
        identifiers = [
            {
                "id_type": r["id_type"],
                "id_value": r["id_value"],
                "source": r["source"],
                "confidence": float(r["confidence"]) if r["confidence"] is not None else None,
                "owner": r["owner"],
            }
            for r in cur.fetchall()
        ]

        # every assertion for the planet AND its host, with canonical disposition mapped; the same
        # Archive row attached to two twins is one claim (value, margins, citation), as in the
        # corpus
        cur.execute(
            f"""
            SELECT sa.attribute, sa.source, sa.value, sa.err_plus, sa.err_minus, sa.unit,
                   sa.source_ref, sa.qualifier,
                   max(sa.observed_at) AS observed_at, dm.canonical_disposition,
                   CASE WHEN sa.candidate_id IS NOT NULL THEN 'candidate' ELSE 'star' END AS level,
                   {set_aside('dm.canonical_disposition')} AS set_aside
            FROM source_assertion sa
            LEFT JOIN disposition_mapping dm
              ON sa.attribute = 'disposition'
             AND dm.source = sa.source AND dm.source_value = sa.value
            WHERE sa.candidate_id = ANY(%(cids)s) OR sa.star_id = ANY(%(sids)s)
            GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 10, 11
            ORDER BY sa.attribute, sa.source, observed_at DESC
            """,
            {"cids": cids, "sids": sids},
        )
        raw_assertions = cur.fetchall()

        # sibling planets of the host (its twins included), one per planet, linking to each
        # planet's own representative
        cur.execute(
            """
            SELECT DISTINCT ON (lower(canonical_name) COLLATE "C")
                   candidate_id, canonical_name, disposition
            FROM candidate
            WHERE star_id = ANY(%(sids)s) AND candidate_id <> ALL(%(cids)s)
            ORDER BY lower(canonical_name) COLLATE "C", candidate_id
            """,
            {"cids": cids, "sids": sids},
        )
        siblings = cur.fetchall()

        # what Roman has imaged of the host (twin rows are one star at one position)
        cur.execute(
            """
            SELECT n_exposures, first_at, last_at, exposure_s, filters, programs
            FROM star_roman WHERE star_id = ANY(%s) ORDER BY n_exposures DESC, star_id LIMIT 1
            """,
            (sids,),
        )
        roman = cur.fetchone()
        same_signal = _same_signal(cur, c, sids)

    attributes = _group_assertions(raw_assertions, c)
    conflict_attributes = [a["attribute"] for a in attributes if a["conflict"]]

    dossier = {
        "candidate": {
            "candidate_id": c["candidate_id"],
            "name": c["canonical_name"],
            "disposition": c["disposition"],
            "period_days": _f(c["period_days"]),
            "planet_radius_re": _f(c["planet_radius_re"]),
            "planet_mass_me": _f(c["planet_mass_me"]),
            "semi_major_axis_au": _f(c["semi_major_axis_au"]),
            # {attribute: calculated | upper_limit | lower_limit | msini} for the values above
            # that are not plain measurements
            "qualifiers": c["qualifiers"],
        },
        "discovery": _discovery(c),
        "star": {
            "star_id": c["star_id"],
            "name": c["host"],
            "tic_id": str(c["tic_id"]) if c["tic_id"] is not None else None,
            "ra_deg": _f(c["ra_deg"]),
            "dec_deg": _f(c["dec_deg"]),
            "teff_k": _f(c["teff_k"]),
            "logg": _f(c["logg"]),
            "rstar_rsun": _f(c["rstar_rsun"]),
            "mstar_msun": _f(c["mstar_msun"]),
            "distance_pc": _f(c["distance_pc"]),
            "qualifiers": c["star_qualifiers"],
        },
        "roman": None if roman is None else {
            "n_exposures": roman["n_exposures"],
            "first_at": roman["first_at"].isoformat(),
            "last_at": roman["last_at"].isoformat(),
            "exposure_s": _f(roman["exposure_s"]),
            "filters": roman["filters"],
            "programs": roman["programs"],
        },
        "identifiers": identifiers,
        "attributes": attributes,
        "conflict_attributes": conflict_attributes,
        "not_in_planet_tables": _only_in_the_koi_table(raw_assertions),
        "sibling_candidates": [
            {"candidate_id": s["candidate_id"], "name": s["canonical_name"],
             "disposition": s["disposition"]}
            for s in siblings
        ],
        "same_signal": same_signal,
    }
    with_preferred_ids(db, [dossier["candidate"], *dossier["sibling_candidates"], *same_signal])
    return dossier


def _own_host_sql(sids: str, name: str) -> str:
    """SQL: what the row of the composite (pscomppars) for the planet ``name`` says of its host,
    as ``{attribute: [value, qualifier]}``."""
    return f"""(
        SELECT coalesce(json_object_agg(sa.attribute, json_build_array(sa.value, sa.qualifier)),
                        json_build_object())
        FROM source_assertion sa
        WHERE sa.star_id = ANY({sids}) AND sa.source = 'pscomppars' AND sa.source_key = {name}
    )"""


def _with_own_host(row: dict[str, Any], qualifiers: str) -> dict[str, Any]:
    """``row`` with the host's values as this planet's own row of the composite has them.

    The composite describes a star once per planet, each time from the paper it prefers for that
    planet, and the graph stores one of them for the star. Every page then showed the first
    planet's: HR 8799 e its host at 7,205 K, where its own row says 7,400. A value that is only
    calculated or a limit does not take the place of a measured one."""
    row, held = dict(row), dict(row[qualifiers])
    for attr, (value, qualifier) in row["own_host"].items():
        if attr in row and (qualifier is None or attr in held):
            row[attr] = value
            held.pop(attr, None)
            if qualifier is not None:
                held[attr] = qualifier
    row[qualifiers] = held
    return row


def _only_in_the_koi_table(claims: list[dict]) -> bool:
    """Whether the KOI table is alone in calling it a planet: NASA's planet tables (ps and
    pscomppars) do not list it. The KOI table still says "CONFIRMED" of a few that NASA has since
    taken off its lists (Kepler-854 b turned out to be a small star)."""
    verdicts = [c for c in claims if c["attribute"] == "disposition"]
    planet = {c["source"] for c in verdicts if c["canonical_disposition"] in PLANET_VERDICTS}
    return planet == {"koi"} and not any(c["source"] in ("ps", "pscomppars") for c in verdicts)


SAME_SPOT_ARCSEC = 2
SAME_PERIOD = Decimal("0.002")


def _same_signal(cur: psycopg.Cursor, c: dict, sids: list[int]) -> list[dict[str, Any]]:
    """Candidates of other stars within ``SAME_SPOT_ARCSEC`` whose period agrees to
    ``SAME_PERIOD``, nearest first. TESS cannot tell such stars apart, and its lists hold some
    dips twice, once as a candidate and once as a false positive (TOI 2183.01 and TOI 1152.01).
    Whole multiples of the period would add none of the pairs in the graph."""
    if None in (c["ra_deg"], c["dec_deg"]) or not c["period_days"]:
        return []
    cur.execute(
        """
        SELECT DISTINCT ON (lower(o.canonical_name) COLLATE "C")
               o.candidate_id, o.canonical_name AS name, s.tic_id, o.disposition, o.period_days,
               3600 * sqrt(power((s.dec_deg - %(dec)s)::float8, 2)
                           + power(least(abs(s.ra_deg - %(ra)s), 360 - abs(s.ra_deg - %(ra)s))
                                   ::float8 * cos(radians(%(dec)s)), 2)) AS sep
        FROM star s JOIN candidate o ON o.star_id = s.star_id
        WHERE s.dec_deg BETWEEN %(dec)s - %(tol)s / 3600.0 AND %(dec)s + %(tol)s / 3600.0
          AND s.star_id <> ALL(%(sids)s)
          AND abs(o.period_days - %(period)s) <= %(same)s * greatest(o.period_days, %(period)s)
        ORDER BY lower(o.canonical_name) COLLATE "C", o.candidate_id
        """,
        {"ra": c["ra_deg"], "dec": c["dec_deg"], "period": c["period_days"], "sids": sids,
         "tol": SAME_SPOT_ARCSEC, "same": SAME_PERIOD},
    )
    near = [r for r in cur.fetchall() if r["sep"] <= SAME_SPOT_ARCSEC]
    return [
        {"candidate_id": r["candidate_id"], "name": r["name"],
         "tic_id": str(r["tic_id"]) if r["tic_id"] is not None else None,
         "disposition": r["disposition"], "period_days": _f(r["period_days"]),
         "sep_arcsec": round(r["sep"], 2)}
        for r in sorted(near, key=lambda r: (r["sep"], r["name"]))
    ]


def _discovery(row: dict) -> dict[str, Any] | None:
    """How, when and by whom the planet was found, or None for one the Archive has not listed."""
    facts = {"method": row["discovery_method"], "year": row["disc_year"],
             "facility": row["disc_facility"]}
    return facts if any(v is not None for v in facts.values()) else None


# the canonical columns that hold a resolved winner, beside the disposition
_RESOLVED = (
    "period_days", "planet_radius_re", "planet_mass_me", "semi_major_axis_au",
    "teff_k", "logg", "rstar_rsun", "mstar_msun", "distance_pc",
)


def _group_assertions(rows: list[dict], canon_row: dict) -> list[dict[str, Any]]:
    """Group raw assertions by attribute into the who-says-what table, computing the per-attribute
    conflict flag and attaching the graph's resolved/canonical value where one exists."""
    # resolved winners the graph already picked, keyed by attribute
    resolved = {attr: _f(canon_row[attr]) for attr in _RESOLVED}
    resolved["disposition"] = canon_row["disposition"]
    qualifiers = {**canon_row["star_qualifiers"], **canon_row["qualifiers"]}

    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["attribute"], []).append(r)

    out: list[dict[str, Any]] = []
    for attr, items in grouped.items():
        meta = ATTRIBUTES.get(attr, {"level": items[0]["level"], "unit": None, "kind": "numeric",
                                     "threshold": 0.10})
        conflict = _attribute_conflict(attr, meta, items)
        out.append({
            "attribute": attr,
            "level": meta["level"],
            "unit": meta.get("unit"),
            "kind": meta["kind"],
            "conflict": conflict,
            "tension": _attribute_tension(attr, meta, items) if conflict else None,
            "resolved": resolved.get(attr),
            "resolved_qualifier": qualifiers.get(attr),
            "assertions": [
                {
                    "source": it["source"],
                    "value": it["value"],
                    # how much larger and how much smaller it can be; null where nobody says
                    "err_plus": _f(it["err_plus"]),
                    "err_minus": _f(it["err_minus"]),
                    "qualifier": it["qualifier"],
                    "set_aside": it.get("set_aside"),
                    "canonical_disposition": it["canonical_disposition"],
                    "source_ref": _clean_ref(it["source_ref"]),
                    "source_url": _ref_url(it["source_ref"]),
                    "observed_at": it["observed_at"].isoformat() if it["observed_at"] else None,
                }
                for it in items
            ],
        })

    # stable, meaningful order: conflicts first, then the primary axes, then the rest
    axis_order = list(ATTRIBUTES.keys())

    def _order(a: dict) -> tuple:
        idx = axis_order.index(a["attribute"]) if a["attribute"] in axis_order else 99
        return (not a["conflict"], idx)

    out.sort(key=_order)
    return out


def _numbers_that_count(attr: str, items: list[dict]) -> list[tuple[Decimal, dict]]:
    """The claims about a number that can disagree with another, each behind its number: no limit,
    no calculated value, none that is set aside, and no period of zero (``_NO_ZERO_PERIOD``)."""
    return [(v, it) for it in items
            if it.get("set_aside") is None and it["qualifier"] is None
            and (v := _num(it["value"])) is not None and (v > 0 or attr != "period_days")]


def _attribute_conflict(attr: str, meta: dict, items: list[dict]) -> bool:
    """True when the sources genuinely disagree on this attribute, by the claims that count."""
    if meta["kind"] == "disposition":
        return len(groups(it["canonical_disposition"] for it in items
                          if it.get("set_aside") is None and it["canonical_disposition"])) >= 2
    threshold = meta.get("threshold")
    if threshold is None:
        return False
    numbers = _numbers_that_count(attr, items)
    values = {v for v, _ in numbers}
    references = {ref for _, it in numbers  # see identity/disagree.py
                  for ref in it.get("references") or [it.get("source_ref") or it["source"]]}
    if len({it["source"] for _, it in numbers}) < 2 or len(references) < 2 or len(values) < 2:
        return False
    return too_far(min(values), max(values), threshold)


def _attribute_tension(attr: str, meta: dict, items: list[dict]) -> dict[str, Any] | None:
    """How far apart the margins leave the claims of a conflict (identity/disagree.py). None for a
    conflict of verdicts, and when nobody gives margins."""
    if meta["kind"] == "disposition":
        return None
    claims = (Claim(v, it["err_plus"], it["err_minus"], it["source_ref"] or it["source"])
              for v, it in _numbers_that_count(attr, items))
    found = tension(claims, meta["threshold"])
    return found and _tension(found.sigma, low=found.low, high=found.high)


def _tension(sigma, **claims) -> dict[str, Any]:
    """A tension as the API gives it. ``by`` is a paper, or the name of a source that cites none."""
    return {"sigma": _f(sigma), **{
        end: {"value": _f(value), "err_plus": _f(up), "err_minus": _f(down), "by": _clean_ref(ref)}
        for end, (value, up, down, ref) in claims.items()}}


# The columns in which identity/disagree.TENSION_SQL returns its two claims.
_TENSION_COLUMNS = {end: (end, f"{end}_up", f"{end}_down", f"{end}_ref") for end in ("low", "high")}


def _tension_of(row: dict) -> dict[str, Any] | None:
    """The tension of a row of the list."""
    if row["sigma"] is None:
        return None
    return _tension(row["sigma"], **{
        end: [row[c] for c in columns] for end, columns in _TENSION_COLUMNS.items()})


# ---------------------------------------------------------------------------------------------
# conflict corpus (browsable, paginated)
# ---------------------------------------------------------------------------------------------
def list_conflicts(
    db: psycopg.Connection, ctype: str, limit: int | None = 50, offset: int = 0,
    q: str = "", dramatic: bool = False, min_sigma: float = 0,
) -> dict[str, Any]:
    """A page of the ``ctype`` conflict corpus (disposition | radius | period | teff), each row
    deep-linking to a target. ``limit=None`` is the whole list, which the CSV is made from.

    ``q`` keeps the planets and hosts that go by what was typed (``_found_ctes``); ``dramatic``
    keeps the disposition rows where a FALSE POSITIVE meets a CONFIRMED or KNOWN PLANET;
    ``min_sigma`` keeps the rows about a number with a tension of at least that
    (identity/disagree.py), so none whose claims have no margins.

    Returns ``{"type", "rows", "total", "unfiltered_total", "as_of", "limit", "offset"}``:
    ``total`` counts the rows the filters keep, and ``as_of`` is the day the graph was built."""
    if ctype not in CONFLICT_TYPES:
        raise ValueError(f"unknown conflict type: {ctype!r}")
    if ctype == "disposition":
        if min_sigma:
            raise ValueError("a verdict has no sigma")
        rows, counts = _list_disposition(db, limit, offset, q, dramatic)
    elif dramatic:
        raise ValueError("only the disposition list has a dramatic kind")
    else:
        rows, counts = _list_numeric(db, ctype, limit, offset, q, min_sigma)
    with_preferred_ids(db, rows)
    return {"type": ctype, "rows": rows, **counts, "limit": limit, "offset": offset}


def _squash(name: str) -> str:
    """A name as the filter compares it, without case, blanks and hyphens: the catalogs write
    "TOI-1836 c" and "TOI 1836.01", and people type either, or neither. The hyphens include those
    that a web page or a paper prints in place of the plain one, for names that are pasted."""
    return re.sub(r"[\s\0\u2010-\u2015\u2212-]+", "", name.lower())


def _squashed(column: str) -> str:
    """SQL: ``_squash`` of a column."""
    return f"translate(lower({column}), ' -', '')"


def _names_typed(q: str) -> list[str]:
    """What the filter looks for, squashed: the text itself, and the name the catalogs use where
    they shorten it. "51 Pegasi" is 51 Peg to them (``api.spellings``)."""
    typed = _squash(q)
    shorter = (r.keys[0] for r in readings(q) if r.id_type is None and len(r.keys) == 1)
    return list(dict.fromkeys([typed, *shorter])) if typed else []


def _found_ctes(attr_level: str, only: str) -> str:
    """CTE ``found``: the rows of a ``conflicted`` set that go by what was typed, each with a name
    or designation that says so (``found_as``).

    A name matches anywhere in it (``%(within)s``), a catalog's number only from its beginning,
    with or without the catalog's word (``%(from_start)s``): someone who types 442 means TOI 442.01
    and not every star with a 442 somewhere in its TIC number. What a host goes by finds all its
    planets, and in a list of hosts a planet finds its host. Twins pool (``_identity_cte``)."""
    key = _squashed("ei.id_value")
    # the KOI table pads its numbers: K00007.01 is KOI-7.01 everywhere else
    goes_by = f"""
        CASE WHEN ei.id_type IN {_NAME_KINDS} THEN {key} LIKE ANY(%(within)s)
             ELSE {key} LIKE %(from_start)s OR ei.id_type || {key} LIKE %(from_start)s
               OR (ei.id_type = 'koi' AND 'koi' || ltrim(ei.id_value, 'K0') LIKE %(from_start)s)
        END"""
    label = _name_label("ei.id_type", "ei.id_value")
    same_planet = "AND (n.eid IS NULL OR n.eid = x.eid)" if attr_level == "candidate_id" else ""
    return f""",
    named AS (
        SELECT ci.host_id, ci.eid, c.canonical_name AS label, false AS plain
        FROM candidate c JOIN candidate_identity ci ON ci.candidate_id = c.candidate_id
        WHERE {_squashed('c.canonical_name')} LIKE ANY(%(within)s)
        UNION ALL
        SELECT ci.host_id, ci.eid, {label}, ei.id_type = 'spelling'
        FROM entity_identifier ei JOIN candidate_identity ci ON ci.candidate_id = ei.candidate_id
        WHERE {goes_by}
        UNION ALL
        SELECT hi.host_id, NULL, s.canonical_name, false
        FROM star s JOIN host_identity hi ON hi.star_id = s.star_id
        WHERE {_squashed('s.canonical_name')} LIKE ANY(%(within)s)
        UNION ALL
        SELECT hi.host_id, NULL, {label}, ei.id_type = 'spelling'
        FROM entity_identifier ei JOIN host_identity hi ON hi.star_id = ei.star_id
        WHERE {goes_by}
    ),
    found AS (
        -- The rows are picked in the join that finds them. Joined back to the set by its key, they
        -- took two seconds for "kepler": the planner cannot know how many rows conflict, expects
        -- one, and went through all the names again for each.
        SELECT DISTINCT ON (x.eid) x.*, n.label AS found_as
        FROM conflicted x
        JOIN candidate_identity ci ON ci.candidate_id = x.eid
        JOIN named n ON n.host_id = ci.host_id {same_planet}
        WHERE {only}
        ORDER BY x.eid, n.plain, n.label
    )"""


def _conflict_page(
    db: psycopg.Connection, cte: str, attr_level: str, columns: str, order: str,
    params: dict[str, Any], q: str, only: str = "true",
) -> tuple[list[dict], dict[str, Any]]:
    """One page of the ``conflicted`` set that ``cte`` ends with, and what is said of the whole
    list (``total``, ``unfiltered_total``, ``as_of``).

    A single statement, because the set is the expensive part of it. A page past the end has no
    rows and still says how long the list is."""
    names = _names_typed(q)
    found = _found_ctes(attr_level, only) if names else f""",
    found AS (SELECT x.*, NULL::text AS found_as FROM conflicted x WHERE {only})"""
    with db.cursor() as cur:
        if names:
            # The planner expects one conflict where there are thousands, and may then read all the
            # names again for each. While the first rebuild after a deploy doubled the tables it
            # did, and "kepler" took 17 s. Without this way of joining the page takes 0.6 s.
            cur.execute("SET LOCAL enable_nestloop = off")
        cur.execute(
            f"""
            {cte}{found},
            page AS (
                SELECT c.candidate_id, c.canonical_name AS target, c.disposition,
                       s.canonical_name AS host, s.tic_id, x.found_as, {columns},
                       row_number() OVER (
                           ORDER BY {order}, c.canonical_name, c.candidate_id) AS place
                FROM found x
                JOIN candidate c ON c.candidate_id = x.eid
                JOIN star s ON s.star_id = c.star_id
                ORDER BY place LIMIT %(limit)s OFFSET %(offset)s
            )
            SELECT whole.*, page.*
            FROM (SELECT (SELECT count(*) FROM found) AS total,
                         (SELECT count(*) FROM conflicted) AS unfiltered_total,
                         (SELECT (created_at AT TIME ZONE 'UTC')::date FROM candidate
                          ORDER BY candidate_id LIMIT 1) AS as_of) whole
            LEFT JOIN page ON true
            ORDER BY page.place
            """,
            {**params, "within": [f"%{like_escape(name)}%" for name in names],
             "from_start": f"{like_escape(names[0])}%" if names else None},
        )
        rows = cur.fetchall()
        if names:
            cur.execute("SET LOCAL enable_nestloop = on")  # the lookups of the page's rows need it
    whole = rows[0]
    page = [r for r in rows if r["candidate_id"] is not None]
    for r in page:
        # worth saying only where the names in the row do not show it
        if any(name in _squash(r[shown]) for shown in ("target", "host") for name in names):
            r["found_as"] = None
    return page, {
        "total": whole["total"],
        "unfiltered_total": whole["unfiltered_total"],
        "as_of": whole["as_of"].isoformat() if whole["as_of"] else None,
    }


def _list_disposition(
    db: psycopg.Connection, limit: int | None, offset: int, q: str, dramatic: bool
) -> tuple[list[dict], dict[str, Any]]:
    page, counts = _conflict_page(
        db, _DISPO_CTE, "candidate_id", "x.dispositions, x.dramatic", "x.dramatic DESC",
        {"limit": limit, "offset": offset}, q, only="x.dramatic" if dramatic else "true",
    )
    ids = [r["candidate_id"] for r in page]
    who = _dispo_by_source(db, ids)

    return [
        {
            "candidate_id": r["candidate_id"],
            "target": r["target"],
            "host": r["host"],
            "tic_id": str(r["tic_id"]) if r["tic_id"] is not None else None,
            "attribute": "disposition",
            "resolved": r["disposition"],
            "dispositions": r["dispositions"],
            "dramatic": r["dramatic"],
            "found_as": r["found_as"],
            "by_source": who.get(r["candidate_id"], []),
        }
        for r in page
    ], counts


def _dispo_by_source(db: psycopg.Connection, candidate_ids: list[int]) -> dict[int, list[dict]]:
    """The per-source canonical dispositions that count, for the page's rows, keyed by the row's
    candidate_id (twin candidates pool; see ``_TWINS_CTE``)."""
    if not candidate_ids:
        return {}
    with db.cursor() as cur:
        cur.execute(
            f"""
            WITH {_identity_cte('candidate_id')}, {_TWINS_CTE['candidate_id']},
            claimed AS (
                SELECT DISTINCT t.eid AS candidate_id, sa.source,
                       dm.canonical_disposition AS canon
                FROM twins t
                JOIN source_assertion sa
                  ON sa.candidate_id = t.candidate_id AND sa.attribute = 'disposition'
                JOIN disposition_mapping dm
                  ON dm.source = sa.source AND dm.source_value = sa.value
            )
            SELECT candidate_id, source, canon FROM (
                SELECT *, {label_set_aside('source', 'canon', 'candidate_id')} AS set_aside
                FROM claimed
            ) c
            WHERE set_aside IS NULL
            ORDER BY candidate_id, source, canon
            """,
            {"ids": candidate_ids},
        )
        out: dict[int, list[dict]] = {}
        for r in cur.fetchall():
            out.setdefault(r["candidate_id"], []).append(
                {"source": r["source"], "disposition": r["canon"]}
            )
    return out


# How many of the shortest period the longest is, for a planet whose every period is a whole number
# of the shortest, to 1% of it. TESS lists the time between two transits it saw far apart, and that
# can be 58 orbits (HD 106315 c).
_MULTIPLE_CTE = """, multiple AS MATERIALIZED (
        SELECT x.eid, round(x.mx / x.mn) AS times
        FROM conflicted x JOIN vals v ON v.eid = x.eid
        GROUP BY x.eid, x.mn, x.mx
        HAVING round(x.mx / x.mn) >= 2
           AND bool_and(abs(v.v / x.mn - round(v.v / x.mn)) <= 0.01)
    )"""


def _list_numeric(
    db: psycopg.Connection, ctype: str, limit: int | None, offset: int, q: str, min_sigma: float
) -> tuple[list[dict], dict[str, Any]]:
    spec = CONFLICT_TYPES[ctype]
    attr = spec["attribute"]
    level = "candidate_id" if spec["level"] == "candidate" else "star_id"
    params = {"attr": attr, "numre": NUM_RE, "threshold": spec["threshold"],
              "limit": limit, "offset": offset, "min_sigma": min_sigma}
    cte = _numeric_conflict_cte(level, with_tension=True)
    # the canonical columns are named after the attribute
    owner = "c" if level == "candidate_id" else "s"
    apart = ", ".join(f"x.{c}" for columns in _TENSION_COLUMNS.values() for c in columns)
    columns = (f"x.mn, x.mx, x.spread, x.n_sources, x.sigma, {apart}, "
               f"{owner}.{attr} AS resolved_value, "
               f"{owner}.qualifiers->>'{attr}' AS resolved_qualifier")
    if ctype == "period":
        cte += _MULTIPLE_CTE
        columns += ", (SELECT m.times FROM multiple m WHERE m.eid = x.eid) AS times"

    page, counts = _conflict_page(db, cte, level, columns, "x.spread DESC", params, q,
                                  only="x.sigma >= %(min_sigma)s" if min_sigma else "true")

    # per-source ranges for just this page, keyed by the row's candidate_id
    by_source = _numeric_by_source(db, attr, page, spec["level"])

    rows = [
        {
            "candidate_id": r["candidate_id"],
            "target": r["target"],
            "host": r["host"],
            "tic_id": str(r["tic_id"]) if r["tic_id"] is not None else None,
            "attribute": attr,
            "unit": spec.get("unit"),
            "resolved": r["disposition"],
            "resolved_value": _f(r["resolved_value"]),
            # a limit can stand outside the range, which is of what the sources measured
            "resolved_qualifier": r["resolved_qualifier"],
            "min": _f(r["mn"]),
            "max": _f(r["mx"]),
            "spread_pct": round(float(r["spread"]) * 100, 1),
            "tension": _tension_of(r),
            "times": int(r["times"]) if r.get("times") is not None else None,
            "n_sources": r["n_sources"],
            "found_as": r["found_as"],
            "by_source": by_source.get(r["candidate_id"], []),
        }
        for r in page
    ]
    return rows, counts


def _numeric_by_source(
    db: psycopg.Connection, attr: str, page: list[dict], level_name: str
) -> dict[int, list[dict]]:
    """Per-source min/max/count of the claims that count, for the page's targets, keyed by
    candidate_id (the row key the web table renders). A source whose every claim is set aside is
    left out. Twin rows pool (see ``_TWINS_CTE``), so ``n`` counts distinct claims
    (value, margins, citation) rather than rows — the same Archive row attached to two twins is one
    claim."""
    if not page:
        return {}
    # For candidate-level, group over the planet's row candidate_id; for star-level, group over
    # the host's row star_id then map to the candidate_id in the page.
    if level_name == "candidate":
        ids = [r["candidate_id"] for r in page]
        with db.cursor() as cur:
            cur.execute(
                f"""
                WITH {_identity_cte('candidate_id')}, {_TWINS_CTE['candidate_id']}
                SELECT t.eid, sa.source, min((sa.value)::numeric) AS mn,
                       max((sa.value)::numeric) AS mx,
                       count(DISTINCT (sa.value, sa.err_plus, sa.err_minus, sa.source_ref)) AS n
                FROM twins t
                JOIN source_assertion sa
                  ON sa.candidate_id = t.candidate_id AND sa.attribute = %(attr)s
                 AND {_NO_ZERO_PERIOD}
                WHERE sa.value ~ %(numre)s AND sa.qualifier IS NULL
                  AND ({number_set_aside()}) IS NULL
                GROUP BY t.eid, sa.source ORDER BY t.eid, sa.source
                """,
                {"attr": attr, "ids": ids, "numre": NUM_RE},
            )
            per_eid: dict[int, list[dict]] = {}
            for r in cur.fetchall():
                per_eid.setdefault(r["eid"], []).append(
                    {"source": r["source"], "min": _f(r["mn"]), "max": _f(r["mx"]), "n": r["n"]}
                )
        return per_eid
    # star-level: the page's candidate_id is the first candidate of the row's star.
    cand_ids = [r["candidate_id"] for r in page]
    with db.cursor() as cur:
        cur.execute(
            "SELECT candidate_id, star_id FROM candidate WHERE candidate_id = ANY(%s)", (cand_ids,)
        )
        star_of = {r["candidate_id"]: r["star_id"] for r in cur.fetchall()}
        star_ids = list(set(star_of.values()))
        cur.execute(
            f"""
            WITH {_identity_cte('star_id')}, {_TWINS_CTE['star_id']}
            SELECT t.eid, sa.source, min((sa.value)::numeric) AS mn,
                   max((sa.value)::numeric) AS mx,
                   count(DISTINCT (sa.value, sa.err_plus, sa.err_minus, sa.source_ref)) AS n
            FROM twins t
            JOIN source_assertion sa ON sa.star_id = t.star_id AND sa.attribute = %(attr)s
            WHERE sa.value ~ %(numre)s AND sa.qualifier IS NULL
              AND ({number_set_aside()}) IS NULL
            GROUP BY t.eid, sa.source ORDER BY t.eid, sa.source
            """,
            {"attr": attr, "ids": star_ids, "numre": NUM_RE},
        )
        per_star: dict[int, list[dict]] = {}
        for r in cur.fetchall():
            per_star.setdefault(r["eid"], []).append(
                {"source": r["source"], "min": _f(r["mn"]), "max": _f(r["mx"]), "n": r["n"]}
            )
    return {cid: per_star.get(sid, []) for cid, sid in star_of.items()}


# ---------------------------------------------------------------------------------------------
# target_conflicts — compact "does anyone disagree?" answer for one target (MCP-friendly)
# ---------------------------------------------------------------------------------------------
def target_conflicts(db: psycopg.Connection, ident: str | int) -> dict[str, Any] | None:
    """Just the conflicting attributes for one target, each with how far apart its claims are and
    the claims by source. Returns None if the target does not resolve."""
    target = resolve_target(db, ident)
    if target is None:
        return None
    conflicts = [
        {
            "attribute": a["attribute"],
            "level": a["level"],
            "unit": a["unit"],
            "resolved": a["resolved"],
            "tension": a["tension"],
            "assertions": a["assertions"],
        }
        for a in target["attributes"]
        if a["conflict"]
    ]
    return {
        "candidate_id": target["candidate"]["candidate_id"],
        "preferred_id": target["candidate"]["preferred_id"],
        "target": target["candidate"]["name"],
        "host": target["star"]["name"],
        "has_conflict": len(conflicts) > 0,
        "conflict_attributes": target["conflict_attributes"],
        "conflicts": conflicts,
    }


# ---------------------------------------------------------------------------------------------
# public addresses — one preferred /target/{id} per planet, the page heads and the sitemap
# ---------------------------------------------------------------------------------------------
# Every identifier of a planet resolves to the same dossier (TOI, KOI, TIC, planet name, the
# numeric id), so each page needs ONE canonical address, and it must name the same planet after
# the nightly rebuild. The numeric candidate_id cannot be one: identity/build.py numbers the
# candidates from 1 again every night. The graph's canonical_name is the preferred
# designation (identity.normalize.canonical_candidate_name: published planet name > TOI > KOI >
# CTOI) and is the address when _resolve_candidate_id brings it back to the same planet; failing
# that, the planet's own TOI, KOI or CTOI designation is, under the same condition. A planet with
# none of these (a second, unanchored "Kepler-9 b" with no designation of its own) has no stable
# address: its pages canonicalise to themselves and it stays out of the sitemap.

# The first lookup _resolve_candidate_id performs for a token, as a correlated expression over a
# name column: the lowest candidate whose canonical name or candidate-level identifier matches.
# Through ``search_key``, whose index narrows it to a row or two before the names are compared.
_NAME_OWNER_SQL = f"""
    (SELECT min(x.candidate_id) FROM ({_NAMES}) x
     WHERE x.search_key = translate(lower({{col}}), ' -', '') AND lower(x.name) = lower({{col}}))"""

_FALLBACK_NAME = re.compile(r"^star \d+$")

# candidate-level designations that survive a rebuild, most preferred first
STABLE_ID_TYPES = ("toi", "koi", "ctoi")


def _path_token(token: str | None) -> bool:
    """A token the resolver reads back as itself from one path segment."""
    return bool(
        token
        and token == token.strip()
        and ascii_int(token) is None  # a numeric token would resolve as a candidate_id
        and "/" not in token  # a path segment cannot carry one
    )


def preferred_target_id(
    eid: int,
    name: str | None,
    name_owner_eid: int | None,
    designations: list[dict[str, Any]] | tuple = (),
) -> str | None:
    """The one path token a planet's pages canonicalise to, or None when it has no stable one.

    Its canonical name when that name resolves back to this planet (``name_owner_eid == eid``),
    else the first of its TOI, KOI and CTOI designations (``{"id_type", "id_value",
    "owner_eid"}``, the owner found the same way) that does. Never the numeric id, which the
    rebuild reassigns. Pure; the owners come from the queries below."""
    if _path_token(name) and name_owner_eid == eid and not _FALLBACK_NAME.match(name or ""):
        return name
    rank = {t: i for i, t in enumerate(STABLE_ID_TYPES)}
    for d in sorted(
        (d for d in designations if d["id_type"] in rank),
        key=lambda d: (rank[d["id_type"]], d["id_value"]),
    ):
        if _path_token(d["id_value"]) and d["owner_eid"] == eid:
            return d["id_value"]
    return None


def planets_of(db: psycopg.Connection, cids: list[int]) -> dict[int, dict[str, Any]]:
    """The planet that each candidate row stands for, keyed by the candidate_id asked for: its
    representative's ``eid``, ``name``, ``disposition``, ``host`` and ``tic_id``, and the
    ``preferred_id`` its page is linked by. One statement, whatever the number of rows, so that a
    list can give every row a link that outlives the nightly rebuild."""
    if not cids:
        return {}
    with db.cursor() as cur:
        cur.execute(
            f"""
            WITH {_identity_cte('candidate_id')},
            asked AS (
                SELECT candidate_id, eid FROM candidate_identity WHERE candidate_id = ANY(%(ids)s)
            ),
            goes_by AS (
                SELECT candidate_id AS eid, 'name' AS id_type, canonical_name AS id_value
                FROM candidate WHERE candidate_id IN (SELECT eid FROM asked)
                UNION
                SELECT ci.eid, ei.id_type, ei.id_value
                FROM candidate_identity ci
                JOIN entity_identifier ei ON ei.candidate_id = ci.candidate_id
                WHERE ci.eid IN (SELECT eid FROM asked) AND ei.id_type IN ('toi', 'koi', 'ctoi')
            ),
            owned AS (
                SELECT g.*, {_NAME_OWNER_SQL.format(col='g.id_value')} AS owner FROM goes_by g
            )
            SELECT a.candidate_id AS asked, a.eid, rep.canonical_name AS name, rep.disposition,
                   s.canonical_name AS host, s.tic_id,
                   min(oi.eid) FILTER (WHERE o.id_type = 'name') AS name_owner_eid,
                   json_agg(json_build_object('id_type', o.id_type, 'id_value', o.id_value,
                                              'owner_eid', oi.eid)) AS designations
            FROM asked a
            JOIN candidate rep ON rep.candidate_id = a.eid
            JOIN star s ON s.star_id = rep.star_id
            JOIN owned o ON o.eid = a.eid
            LEFT JOIN candidate_identity oi ON oi.candidate_id = o.owner
            GROUP BY a.candidate_id, a.eid, rep.candidate_id, s.star_id
            """,
            {"ids": cids},
        )
        rows = cur.fetchall()
    return {
        r["asked"]: {
            "eid": r["eid"],
            "name": r["name"],
            "disposition": r["disposition"],
            "host": r["host"],
            "tic_id": r["tic_id"],
            "preferred_id": preferred_target_id(r["eid"], r["name"], r["name_owner_eid"],
                                                r["designations"]),
        }
        for r in rows
    }


def with_preferred_ids(db: psycopg.Connection, rows: list[dict[str, Any]]) -> None:
    """Give each row that names a planet by its ``candidate_id`` the ``preferred_id`` its page is
    linked by. A row without a number (a TOI the graph no longer has) gets None, like a planet that
    has no lasting address."""
    planets = planets_of(db, [r["candidate_id"] for r in rows if r["candidate_id"] is not None])
    for r in rows:
        planet = planets.get(r["candidate_id"])
        r["preferred_id"] = planet["preferred_id"] if planet else None


def graph_stamp(db: psycopg.Connection) -> str | None:
    """What changes when the graph is rebuilt: the first candidate's insert time and the highest
    candidate_id (both read off the primary key). None for an empty graph."""
    with db.cursor() as cur:
        cur.execute(
            "SELECT (SELECT created_at FROM candidate ORDER BY candidate_id LIMIT 1) AS t, "
            "(SELECT max(candidate_id) FROM candidate) AS n"
        )
        row = cur.fetchone()
    t, n = (row["t"], row["n"]) if isinstance(row, dict) else row
    return None if t is None else f"{t.isoformat()}#{n}"


def target_head_facts(db: psycopg.Connection, ident: str) -> dict[str, Any] | None:
    """What a /target/{ident} page head and its prerendered body say, or None when nothing
    resolves: the resolver's indexed lookups, then ``head_facts_for`` (one statement)."""
    cid = _resolve_candidate_id(db, ident)
    if cid is None:
        return None
    return head_facts_for(db, [cid]).get(cid)


def head_facts_for(db: psycopg.Connection, cids: list[int]) -> dict[int, dict[str, Any]]:
    """The head facts of each planet in ``cids``, keyed by the candidate_id asked for (a twin
    maps to its representative's facts). One statement, whatever the number of planets.

    Per planet it gathers the representative row and host, every claim on the planet and its
    host (the conflict flags come from the same ``_attribute_conflict`` the dossier uses, so the
    head and the page agree), how many references the Archive's per-publication table (ps) cites
    for each attribute's claims that count, the crosswalk, how it was found, and the owner of its
    canonical name and of each of its TOI, KOI and CTOI designations (for
    ``preferred_target_id``). Every lookup inside it goes through an index (candidate_id,
    star_id) except the owner lookups, which match case-insensitively exactly as the resolver
    does."""
    if not cids:
        return {}
    with db.cursor() as cur:
        cur.execute(
            f"""
            WITH {_identity_cte('candidate_id')},
            grp AS (
                SELECT candidate_id AS asked, eid, host_id FROM candidate_identity
                WHERE candidate_id = ANY(%(ids)s)
            )
            SELECT grp.asked, rep.candidate_id AS eid, rep.canonical_name AS name,
                   rep.disposition, rep.period_days, rep.planet_radius_re, rep.planet_mass_me,
                   rep.semi_major_axis_au, rep.discovery_method, rep.disc_year,
                   rep.disc_facility, rep.qualifiers || s.qualifiers AS qualifiers,
                   s.canonical_name AS host, s.tic_id, s.teff_k, s.distance_pc,
                   {_own_host_sql('m.sids', 'rep.canonical_name')} AS own_host,
                   (SELECT coalesce(json_agg(json_build_object(
                               'attribute', attribute, 'source', source, 'value', value,
                               'qualifier', qualifier, 'set_aside', set_aside,
                               'canonical_disposition', canonical_disposition,
                               'references', papers)
                           ORDER BY attribute, source, value), '[]'::json)
                    FROM (SELECT attribute, source, value, qualifier, set_aside,
                                 canonical_disposition, json_agg(DISTINCT reference) AS papers
                    FROM (
                        SELECT sa.attribute, sa.source, sa.value, sa.qualifier,
                               dm.canonical_disposition,
                               {set_aside('dm.canonical_disposition')} AS set_aside,
                               {REFERENCE} AS reference
                        FROM source_assertion sa
                        LEFT JOIN disposition_mapping dm
                          ON sa.attribute = 'disposition'
                         AND dm.source = sa.source AND dm.source_value = sa.value
                        WHERE sa.candidate_id = ANY(m.cids)
                        UNION ALL
                        SELECT sa.attribute, sa.source, sa.value, sa.qualifier, NULL,
                               {number_set_aside()}, {REFERENCE}
                        FROM source_assertion sa
                        WHERE sa.star_id = ANY(m.sids)
                    ) every_claim GROUP BY 1, 2, 3, 4, 5, 6) claims) AS claims,
                   (SELECT coalesce(json_object_agg(attribute, n), '{{}}'::json)
                    FROM (
                        SELECT x.attribute, count(DISTINCT x.source_ref) AS n
                        FROM (
                            SELECT sa.attribute, sa.source_ref FROM source_assertion sa
                            WHERE sa.candidate_id = ANY(m.cids) AND sa.source = 'ps'
                              AND {number_set_aside()} IS NULL
                            UNION ALL
                            SELECT sa.attribute, sa.source_ref FROM source_assertion sa
                            WHERE sa.star_id = ANY(m.sids) AND sa.source = 'ps'
                              AND {number_set_aside()} IS NULL
                        ) x
                        WHERE x.source_ref IS NOT NULL
                        GROUP BY x.attribute
                    ) refs) AS ps_references,
                   (SELECT coalesce(json_agg(json_build_object(
                               'id_type', id_type, 'id_value', id_value, 'owner', owner)
                           ORDER BY owner, id_type, id_value), '[]'::json)
                    FROM (
                        SELECT id_type, id_value, 'candidate' AS owner FROM entity_identifier
                        WHERE candidate_id = ANY(m.cids)
                        UNION
                        SELECT id_type, id_value, 'star' FROM entity_identifier
                        WHERE star_id = ANY(m.sids)
                    ) ids) AS identifiers,
                   (SELECT oi.eid FROM candidate_identity oi
                    WHERE oi.candidate_id = {_NAME_OWNER_SQL.format(col='rep.canonical_name')}
                   ) AS name_owner_eid,
                   (SELECT coalesce(json_agg(json_build_object(
                               'id_type', ei.id_type, 'id_value', ei.id_value,
                               'owner_eid', (SELECT oi.eid FROM candidate_identity oi
                                             WHERE oi.candidate_id =
                                             {_NAME_OWNER_SQL.format(col='ei.id_value')}))
                           ORDER BY ei.id_type, ei.id_value), '[]'::json)
                    FROM entity_identifier ei
                    WHERE ei.candidate_id = ANY(m.cids)
                      AND ei.id_type IN ('toi', 'koi', 'ctoi')) AS designations
            FROM grp
            JOIN candidate rep ON rep.candidate_id = grp.eid
            JOIN star s ON s.star_id = rep.star_id
            CROSS JOIN LATERAL (
                SELECT ARRAY(SELECT t.candidate_id FROM candidate_identity t
                             WHERE t.eid = grp.eid) AS cids,
                       ARRAY(SELECT h.star_id FROM host_identity h
                             WHERE h.host_id = grp.host_id) AS sids
            ) m
            """,
            {"ids": list(cids)},
        )
        rows = cur.fetchall()
    return {row["asked"]: _head_facts(row) for row in rows}


def _head_facts(row: dict[str, Any]) -> dict[str, Any]:
    row = _with_own_host(row, "qualifiers")
    claims = row["claims"]
    by_attr: dict[str, list[dict]] = {}
    for c in claims:
        by_attr.setdefault(c["attribute"], []).append(c)
    conflicts = [
        attr for attr, meta in ATTRIBUTES.items()
        if attr in by_attr and _attribute_conflict(attr, meta, by_attr[attr])
    ]
    return {
        "eid": row["eid"],
        "preferred_id": preferred_target_id(row["eid"], row["name"], row["name_owner_eid"],
                                            row["designations"]),
        "name": row["name"],
        "disposition": row["disposition"],
        "period_days": _f(row["period_days"]),
        "planet_radius_re": _f(row["planet_radius_re"]),
        "planet_mass_me": _f(row["planet_mass_me"]),
        "semi_major_axis_au": _f(row["semi_major_axis_au"]),
        "qualifiers": row["qualifiers"],
        "host": row["host"],
        "tic_id": str(row["tic_id"]) if row["tic_id"] is not None else None,
        "teff_k": _f(row["teff_k"]),
        "distance_pc": _f(row["distance_pc"]),
        "discovery_method": row["discovery_method"],
        "disc_year": row["disc_year"],
        "disc_facility": row["disc_facility"],
        "claims": claims,
        "ps_references": row["ps_references"],
        "identifiers": row["identifiers"],
        "conflict_attributes": conflicts,
        "not_in_planet_tables": _only_in_the_koi_table(claims),
    }


def resolve_names(db: psycopg.Connection, names: list[str]) -> dict[str, int]:
    """Each name's candidate_id as ``_resolve_candidate_id`` finds it, for a list of names. Names
    that resolve to nothing are absent."""
    found = {name: _resolve_candidate_id(db, name) for name in names}
    return {name: cid for name, cid in found.items() if cid is not None}


def named_planets(db: psycopg.Connection) -> list[dict[str, Any]]:
    """The planets that have a name of their own, by that name: ``{"candidate_id", "name",
    "planet", "host", "host_name", "preferred_id"}``. ``host_name`` is the star's own name, or
    None. One planet of 55 Cnc has two names, of which one began as a misspelling."""
    with db.cursor() as cur:
        cur.execute(
            f"""
            WITH {_identity_cte('candidate_id')}
            SELECT ci.eid AS candidate_id, string_agg(DISTINCT ei.id_value, ' or ') AS name,
                   c.canonical_name AS planet, s.canonical_name AS host,
                   (SELECT string_agg(DISTINCT h.id_value, ' or ')
                    FROM entity_identifier h JOIN host_identity hi ON hi.star_id = h.star_id
                    WHERE hi.host_id = ci.host_id AND h.id_type = 'proper_name') AS host_name
            FROM entity_identifier ei
            JOIN candidate_identity ci ON ci.candidate_id = ei.candidate_id
            JOIN candidate c ON c.candidate_id = ci.eid
            JOIN star s ON s.star_id = c.star_id
            WHERE ei.id_type = 'proper_name'
            GROUP BY ci.eid, ci.host_id, c.canonical_name, s.canonical_name
            """,
            {"ids": [r["candidate_id"] for r in cur.execute(
                "SELECT candidate_id FROM entity_identifier "
                "WHERE id_type = 'proper_name' AND candidate_id IS NOT NULL").fetchall()]},
        )
        planets = sorted(cur.fetchall(), key=lambda p: fold(p["name"]).lower())
    with_preferred_ids(db, planets)
    return planets


# Confirmed planets whose canonical name is a designation, not a name, stay out of the sitemap:
# the build spells those "TOI 700.01", "KOI K00752.01", "CTOI ..." or "star 12" (with a space),
# while a published name such as "TOI-700 d" or "KOI-142 c" takes a hyphen.
_DESIGNATION = re.compile(r"^(?:TOI|KOI|CTOI) |^star \d+$")


def sitemap_targets(db: psycopg.Connection) -> list[dict[str, Any]]:
    """The planets whose pages carry something worth indexing, one row per planet:
    ``{"eid", "preferred_id", "name", "reason"}``, ordered by eid. A planet with no stable
    address (``preferred_target_id`` is None) is left out: its only address is renumbered.

    Kept: named planets (CONFIRMED, KNOWN_PLANET or CONTROVERSIAL), and every planet or host with at
    least one recorded conflict (any attribute with a threshold in ``ATTRIBUTES``, counted on the
    same guarded identity as the corpus; a host's conflict lists its representative planet).
    Thin pages (an unconflicted candidate, a false positive nobody disputes) are left out. Full
    scans, one per conflict attribute: the caller caches the result."""
    conflicted: set[int] = set()
    with db.cursor() as cur:
        cur.execute(f"{_DISPO_CTE} SELECT eid FROM conflicted")
        conflicted.update(r["eid"] for r in cur.fetchall())
        for attr, meta in ATTRIBUTES.items():
            if meta["kind"] != "numeric" or meta.get("threshold") is None:
                continue
            level = "candidate_id" if meta["level"] == "candidate" else "star_id"
            cur.execute(
                f"{_numeric_conflict_cte(level)} SELECT eid FROM conflicted",
                {"attr": attr, "numre": NUM_RE, "threshold": meta["threshold"]},
            )
            conflicted.update(r["eid"] for r in cur.fetchall())
        cur.execute(
            f"""
            WITH {_identity_cte()}
            SELECT candidate_id AS eid, canonical_name AS name
            FROM candidate
            WHERE candidate_id IN (SELECT eid FROM candidate_identity)
              AND (candidate_id = ANY(%(conflicted)s) OR disposition IN {PLANET_VERDICTS})
            ORDER BY candidate_id
            """,
            {"conflicted": sorted(conflicted)},
        )
        # confirmed, but known only by a designation: a thin page
        listed = [r["eid"] for r in cur.fetchall()
                  if r["eid"] in conflicted or not _DESIGNATION.match(r["name"] or "")]
    planets = planets_of(db, listed)
    out = []
    for eid in listed:
        planet = planets[eid]
        if planet["preferred_id"] is None:
            continue  # no address that survives the rebuild: nothing stable to list
        out.append({"eid": eid, "preferred_id": planet["preferred_id"], "name": planet["name"],
                    "reason": "conflict" if eid in conflicted else "confirmed"})
    return out


# ---------------------------------------------------------------------------------------------
# attribution
# ---------------------------------------------------------------------------------------------
# Where the sibling satellite app lives. It moves to its own domain independently of this one, so
# the link is configuration, not code: ORBITAL_ORIGIN (scheme + host, no path) overrides it.
ORBITAL_ORIGIN_DEFAULT = "https://orbital.vibcreates.com"


def orbital_origin() -> str:
    """The satellite app's origin, from ORBITAL_ORIGIN, without a trailing slash."""
    return (os.environ.get("ORBITAL_ORIGIN") or ORBITAL_ORIGIN_DEFAULT).strip().rstrip("/")


def attribution() -> dict[str, Any]:
    """Data provenance + citations. No DB access; static but for the satellite app's origin."""
    return {
        "summary": (
            "ExoDossier surfaces where the exoplanet archives disagree, with full provenance. It "
            "does not adjudicate or confirm. All catalog data is the property of its sources, "
            "retrieved under their public-use terms; please cite them, not this tool."
        ),
        "sources": [
            {
                "name": "NASA Exoplanet Archive",
                "operator": "NASA Exoplanet Science Institute / IPAC / Caltech",
                "used_for": "TOI table, KOI cumulative, Planetary Systems (ps) per-publication "
                            "rows, and the Composite (pscomppars) table, via the TAP service.",
                "url": "https://exoplanetarchive.ipac.caltech.edu/",
                "citation": (
                    "This research has made use of the NASA Exoplanet Archive, operated by "
                    "the California Institute of Technology, under contract with the National "
                    "Aeronautics and Space Administration under the Exoplanet Exploration Program."
                ),
            },
            {
                "name": "ExoFOP-TESS",
                "operator": "Exoplanet Follow-up Observing Program / IPAC / Caltech",
                "used_for": "TESS Objects of Interest (TOI) and Community TOI (CTOI) lists.",
                "url": "https://exofop.ipac.caltech.edu/tess/",
                "citation": (
                    "This paper includes data collected by the ExoFOP-TESS website, operated by "
                    "IPAC/Caltech under contract with NASA."
                ),
            },
            {
                "name": "TESS Mission",
                "operator": "NASA / MIT",
                "used_for": "TESS produced the TOI and CTOI candidates this catalog reconciles, "
                            "and its light curves (SPOC, TESS-SPOC and QLP) are what the "
                            "light-curve check searches.",
                "url": "https://tess.mit.edu/",
                "citation": (
                    "Funding for TESS is provided by NASA's Science Mission Directorate."
                ),
            },
            {
                # MAST's own TESS acknowledgement, from
                # https://archive.stsci.edu/publishing/mission-acknowledgements (read 2026-11-13).
                # The page writes the contract number with an en dash; it is a hyphen here.
                "name": "MAST",
                "operator": "Mikulski Archive for Space Telescopes, Space Telescope Science "
                            "Institute (STScI)",
                "used_for": "The TESS light curves (SPOC, TESS-SPOC and QLP) that the light-curve "
                            "check downloads and searches.",
                "url": "https://archive.stsci.edu/",
                "citation": (
                    "This paper includes data collected with the TESS mission, obtained from the "
                    "MAST data archive at the Space Telescope Science Institute (STScI). Funding "
                    "for US Institutions for the TESS mission is provided by the NASA Explorer "
                    "Program. STScI is operated by the Association of Universities for Research "
                    "in Astronomy, Inc., under NASA contract NAS5-26555."
                ),
            },
            {
                # the mission's own wording, from
                # https://roman-docs.stsci.edu/roman-acknowledgements-and-citation-guidelines
                # (read 2026-12-22). Its last sentence is to name the programs and their ids: they
                # grow with every night, so it points at the page that lists them.
                "name": "Nancy Grace Roman Space Telescope",
                "operator": "NASA, with the Space Telescope Science Institute (STScI) and "
                            "Caltech/IPAC",
                "used_for": "MAST's list of public Wide Field Instrument exposures and the sky "
                            "outline of each detector, which tell the site which catalogued stars "
                            "Roman has imaged, and in which observing program. No image is copied.",
                "url": "https://science.nasa.gov/mission/roman-space-telescope/",
                "citation": (
                    "This work is based in part on observations made with the NASA Nancy Grace "
                    "Roman Space Telescope. Roman is supported by NASA's Science Mission "
                    "Directorate. The data were obtained from the Mikulski Archive for Space "
                    "Telescopes at the Space Telescope Science Institute, which is operated by the "
                    "Association of Universities for Research in Astronomy, Inc., under NASA "
                    "contract NAS5-26555 for Roman. These observations are associated with the "
                    "programs listed, with their program IDs, on this site's Roman Space "
                    "Telescope page."
                ),
            },
            {
                # ExoDossier loads no satellite data itself: api/routers/twoskies.py reads the oei
                # graph. CelesTrak publishes no acknowledgement wording of its own, so it is
                # credited by name; GCAT's short citation is the one its page asks for
                # (https://planet4589.org/space/gcat, read 2026-11-13).
                "name": "CelesTrak, Space-Track and GCAT",
                "operator": "Dr. T.S. Kelso (CelesTrak), the Space-Track service and Jonathan C. "
                            "McDowell (GCAT), read through Orbital Economy Intelligence",
                "used_for": "The follow-up line-of-sight tool reads the satellite catalog, the "
                            "element sets and the owners from Orbital Economy Intelligence, which "
                            "builds them from CelesTrak's satellite catalog and element sets, "
                            "Space-Track's element-set history and Jonathan McDowell's GCAT.",
                "url": f"{orbital_origin()}/",
                "citation": (
                    "Satellite catalog and element-set data from CelesTrak (celestrak.org), "
                    "maintained by Dr. T.S. Kelso, and from Space-Track (space-track.org). "
                    "Owner data draws on GCAT: McDowell, J, 2020: General Catalog of Artificial "
                    "Space Objects, https://planet4589.org/space/gcat."
                ),
            },
        ],
        "notes": (
            "Disposition vocabularies are mapped to a canonical taxonomy (CONFIRMED, KNOWN_PLANET, "
            "CONTROVERSIAL, CANDIDATE, AMBIGUOUS, FALSE_POSITIVE). Conflict counts are recomputed "
            "live from the identity graph, so they change as the catalogs refresh and no longer "
            "match the figures in the frozen v0 conflict report of July 15, 2026. That report also "
            "counted duplicate rows, the label NASA gives each published set of values, and "
            "placeholder values."
        ),
    }


# ---------------------------------------------------------------------------------------------
# tiny helpers
# ---------------------------------------------------------------------------------------------
def _f(value: Any) -> float | None:
    """Decimal/None -> float/None for clean JSON."""
    return float(value) if value is not None else None


def _iso_row(row: dict) -> dict:
    """Copy a ledger row with any datetime rendered ISO for JSON."""
    out = dict(row)
    for k, v in out.items():
        if hasattr(v, "isoformat"):
            out[k] = v.isoformat()
    return out


def _clean_ref(ref: str | None) -> str | None:
    """The ps ``source_ref`` ships an HTML <a> tag; pull out the human citation text.

    The text inside the tag is HTML too, so entities come through as written: "Gajdo&scaron;
    et al. 2019", "Fulton &amp; Petigura 2018". Decode them once, after the tags are gone, so a
    decoded "&lt;" can never be mistaken for a tag."""
    if not ref:
        return ref
    import re

    text = html.unescape(re.sub(r"<[^>]+>", "", ref)).strip()
    return text or None


# The places the Archive's references really lead to, counted in its tables: ADS and its successor
# SciX for the papers, two journals for a few of their own, the Archive's and ExoFOP's pages for a
# table.
_REF_HOSTS = frozenset({
    "ui.adsabs.harvard.edu", "scixplorer.org", "www.nature.com", "www.proceedings.bas.bg",
    "exoplanetarchive.ipac.caltech.edu", "exofop.ipac.caltech.edu",
})
_REF_LINK = re.compile(r"""<a\b[^>]*?\shref\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)


def _ref_url(ref: str | None) -> str | None:
    """Where the stored citation links to, beside ``_clean_ref``'s text: an https address on one of
    ``_REF_HOSTS``, else None. The tag is somebody else's HTML, so an address is all that leaves it,
    and only one a reader of the Archive would be sent to as well."""
    link = _REF_LINK.search(ref or "")
    if link is None:
        return None
    # the Archive writes the "&" of "2017A&A" raw today; HTML may just as well spell it out
    url = link[1].replace("&amp;", "&")
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme == "https" and parts.netloc in _REF_HOSTS else None
