"""Assertion -> canonical resolver. Precedence is config (precedence.yml), not code.

For each candidate/star and attribute the resolver applies the per-attribute source precedence and
writes the winner to the canonical column; losing assertions stay queryable in source_assertion
("disagreements are data, not errors"). A value a source gives outright beats one the Archive
calculated, and either beats a limit, whichever source each came from, unless the limit is of a
source that comes first and rules the value out; the row's `qualifiers` says which kind won.
(Outright does not always mean measured: a published radius of a planet that never crosses its star
comes from its light and a model.) A claim that does not count as a disagreement
(identity/disagree.py: a replaced table, a placeholder, a failed fit) wins only when there is no
other. Disposition resolves through the disposition_mapping table (per-source vocabulary ->
canonical taxonomy). No commit — the caller owns the transaction. Ported in shape from the
satellite platform's identity/resolve.py.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import yaml
from psycopg.types.json import Jsonb

from identity.disagree import label_set_aside, number_set_aside

_PRECEDENCE_DEFAULT = Path(__file__).with_name("precedence.yml")

_CANDIDATE_NUM = ["period_days", "planet_radius_re", "planet_mass_me", "semi_major_axis_au"]
_STAR_NUM = ["teff_k", "logg", "rstar_rsun", "mstar_msun", "distance_pc"]

# How far each kind of claim (source_assertion.qualifier) is from a measurement, nearest first. A
# minimum mass is measured; it is only the tilt of the orbit that is unknown.
_RANK = {None: 0, "msini": 0, "calculated": 1, "lower_limit": 2, "upper_limit": 2}
_LAST_RESORT = 3  # a claim that identity/disagree.py sets aside


def load_precedence(path=None) -> dict:
    with open(path or _PRECEDENCE_DEFAULT) as fh:
        return yaml.safe_load(fh)


# Among one source's equal claims the last in this order is kept, so the winner depends on what the
# claims say and not on the order NASA sent its rows in. A star takes the row of its first planet by
# name (its other planets' pages show their own rows: api/queries.py). A candidate takes the CTOI it
# is named after, the last. assertion_id is the order identity/assertions.py writes one object's
# claims in: by content, NASA's default solution last.
_ORDER = {"candidate_id": "source_key, assertion_id", "star_id": "source_key DESC, assertion_id"}


def _claims(conn, entity_col: str, attribute: str) -> dict[int, dict[str, tuple]]:
    """{entity_id: {source: (value, qualifier, rank)}} for one attribute: each source's claim that
    is nearest to a measurement, and among equals the last in ``_ORDER``. A disposition's value is
    its canonical one; a label without a mapping has none and cannot win."""
    value, joined, why = "sa.value", "", number_set_aside("sa")
    if attribute == "disposition":
        value = "dm.canonical_disposition"
        joined = ("JOIN disposition_mapping dm "
                  "ON dm.source = sa.source AND dm.source_value = sa.value")
        why = label_set_aside("sa.source", value, f"sa.{entity_col}")
    out: dict[int, dict[str, tuple]] = defaultdict(dict)
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT sa.{entity_col}, sa.source, {value}, sa.qualifier, {why} "
            f"FROM source_assertion sa {joined} "
            f"WHERE sa.attribute = %s AND sa.{entity_col} IS NOT NULL "
            f"ORDER BY {_ORDER[entity_col]}",
            (attribute,),
        )
        for eid, source, claimed, qualifier, set_aside in cur.fetchall():
            rank = _RANK[qualifier] if set_aside is None else _LAST_RESORT
            held = out[eid].get(source)
            if held is None or rank <= held[2]:
                out[eid][source] = (claimed, qualifier, rank)
    return out


def _rules_out(limit: tuple, claim: tuple) -> bool:
    """Whether ``limit`` is a published limit that leaves no room for ``claim``. A minimum mass
    under a lower limit fits: the planet can be heavier than both."""
    if limit[1] not in ("upper_limit", "lower_limit"):
        return False
    try:
        bound, value = float(limit[0]), float(claim[0])
    except (TypeError, ValueError):
        return False
    return value > bound if limit[1] == "upper_limit" else value < bound and claim[1] != "msini"


def _pick(by_source: dict[str, tuple], order: list[str]) -> tuple | None:
    """The winning claim: the nearest to a measurement, then the precedence order. A limit of a
    source ahead of the winner takes its place when it rules the winner out: the page of
    Kepler-323 b, a planet of 1.4 Earth radii, opened with the 684 Earth masses of a 2014 paper,
    and NASA's composite table says less than 3.9."""
    ranked = [by_source[src] for src in order if src in by_source]
    best = min(ranked, key=lambda claim: claim[2], default=None)
    ahead = ranked[:ranked.index(best)] if best is not None else []
    return next((claim for claim in ahead if _rules_out(claim, best)), best)


def _resolve_numeric(conn, entity_col, table, id_col, attribute, order, qualifiers) -> int:
    """Write each entity's winning value for one attribute, and note its qualifier (if it has one)
    in ``qualifiers`` ({entity_id: {attribute: qualifier}})."""
    data = _claims(conn, entity_col, attribute)
    winners = []
    for eid, by_source in data.items():
        picked = _pick(by_source, order)
        if picked is None:
            continue
        try:
            value = float(picked[0])
        except (TypeError, ValueError):
            continue
        winners.append((value, eid))
        if picked[1] is not None:
            qualifiers[eid][attribute] = picked[1]
    with conn.cursor() as cur:
        cur.executemany(
            f"UPDATE {table} SET {attribute} = %s, updated_at = now() WHERE {id_col} = %s",
            winners,
        )
    return len(winners)


def _write_qualifiers(conn, table, id_col, qualifiers: dict[int, dict[str, str]]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            f"UPDATE {table} SET qualifiers = %s WHERE {id_col} = %s",
            [(Jsonb(kinds), eid) for eid, kinds in qualifiers.items() if kinds],
        )


def _resolve_discovery(conn) -> int:
    """How, when and by whom each planet was found, from the composite table's newest pull. When
    two of its planets meet in one candidate, the one the candidate is named after speaks."""
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH latest AS (
                SELECT max(r.ingest_run_id) AS run FROM raw_pscomppars r
                JOIN ingest_run i USING (ingest_run_id) WHERE i.status = 'ok'
            ), facts AS (
                SELECT DISTINCT ON (c.candidate_id)
                       c.candidate_id, p.discovery_method, p.disc_year, p.disc_facility
                FROM raw_pscomppars p
                JOIN latest ON p.ingest_run_id = latest.run
                JOIN entity_identifier ei ON ei.id_type = 'name' AND ei.source = 'nea'
                     AND ei.id_value = p.pl_name
                JOIN candidate c ON c.candidate_id = ei.candidate_id
                ORDER BY c.candidate_id, (p.pl_name = c.canonical_name) DESC, p.pl_name
            )
            UPDATE candidate c
            SET discovery_method = NULLIF(f.discovery_method, ''), disc_year = f.disc_year,
                disc_facility = NULLIF(f.disc_facility, '')
            FROM facts f WHERE f.candidate_id = c.candidate_id
            """
        )
        return cur.rowcount


def _unmapped_dispositions(conn) -> list[tuple[str, str]]:
    """Every (source, value) that disposition_mapping has no word for: such a claim has no verdict
    and no vote. Read from the claims themselves, because a planet's verdict is settled by its
    first source: NASA's six 'Kepler Project Candidate (...)' labels went unnoticed behind it."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT sa.source, sa.value FROM source_assertion sa "
            "WHERE sa.attribute = 'disposition' AND NOT EXISTS ("
            "    SELECT 1 FROM disposition_mapping dm "
            "    WHERE dm.source = sa.source AND dm.source_value = sa.value) ORDER BY 1, 2"
        )
        return [(source, value) for source, value in cur.fetchall()]


def _resolve_disposition(conn, order, stats) -> None:
    """The canonical verdict of each candidate's first source by precedence. A value without a
    mapping is reported rather than guessed."""
    winners = []
    for cand_id, by_source in _claims(conn, "candidate_id", "disposition").items():
        picked = _pick(by_source, order)
        if picked is not None:
            winners.append((picked[0], cand_id))
    with conn.cursor() as cur:
        cur.executemany(
            "UPDATE candidate SET disposition = %s, updated_at = now() WHERE candidate_id = %s",
            winners,
        )
    stats["disposition_resolved"] = len(winners)
    stats["unmapped_dispositions"] = _unmapped_dispositions(conn)


def resolve(conn, precedence_path=None) -> dict:
    """Resolve every configured attribute for every candidate + star. Returns coverage stats."""
    prec = load_precedence(precedence_path)
    stats: dict = {}
    for level, attributes in (("candidate", _CANDIDATE_NUM), ("star", _STAR_NUM)):
        qualifiers: dict[int, dict[str, str]] = defaultdict(dict)
        for attr in attributes:
            stats[f"{level}_{attr}_resolved"] = _resolve_numeric(
                conn, f"{level}_id", level, f"{level}_id", attr, prec[attr], qualifiers
            )
        _write_qualifiers(conn, level, f"{level}_id", qualifiers)
    _resolve_disposition(conn, prec["disposition"], stats)
    stats["discovery_resolved"] = _resolve_discovery(conn)
    return stats
