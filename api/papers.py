"""What the papers that NASA's archive took in lately say of its planets.

NASA's per-publication table (``ps``) has the day on which the archive released each set of
values. Most weeks bring a few papers on planets that were on the list already, and the site
showed only what came of it: in November 2026 the mass of K2-105 b went from 15.4 to 5.0 Earth
masses, and its page had no word on when, or that it was news.

* A paper is **released** on the first day on which the archive had it for that planet. Another
  set of values out of the same paper is no news. A set that the archive corrects gets a new day,
  so the copies of the table that are kept here have a say too (scripts/prune_snapshots.py: the
  first of every month). A paper that one of them has was there by its day, and is marked
  ``corrected`` when the day before that is not known any more.
* A planet is **new** when no paper confirmed it before that day.
* A number of a planet that the archive had has **changed** when it is 1 % or more away from the
  one in the latest paper before. The archive also catches up on old papers: one that came out
  before the paper it would be compared to is no news.
* It is the **first** one when no earlier paper has that number.
* A minimum mass is compared to a minimum mass, and a mass to a mass. The first mass of a planet of
  which only the ``minimum`` was known is a first number; a minimum mass of a planet whose mass is
  known is no news.
* A limit, and what identity/disagree.py sets aside, is not a number here.
* A paper can give several ``solutions``, mostly for a planet found by microlensing. The one that
  NASA shows stands for it, with how many there are.

``sigma`` is how far apart the two are by their margins, as in the conflict lists.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any, NamedTuple

import psycopg

from api.queries import _clean_ref, _f, _num, _ref_url, planets_of
from identity.disagree import Claim, number_set_aside, tension

DAYS = 90
KINDS = ("changed", "first", "new")
NUMBERS = ("planet_radius_re", "planet_mass_me", "period_days")
CHANGED = 0.01  # two numbers that are closer than this are the same number

# From this many sigma on, the margins do not explain a change (web/src/lib/margins.ts).
SURE = 3
LARGEST_SHOWN = 4


class Paper(NamedTuple):
    """One paper on one planet, and the numbers it gives."""

    planet: str
    ref: str
    released: str
    corrected: bool  # ``released`` is the day of the first copy kept here that has it
    published: str
    confirms: bool
    is_default: bool  # NASA shows its numbers first
    candidate_id: int
    numbers: dict[str, dict[str, Any]]


# Every paper on each planet that has one of the last ``days`` days, counted back from the newest
# release: the archive releases on Thursdays, and none for some weeks at the end of a year. They are
# read from the pull that the graph was built from: the numbers of a newer one are not there yet.
_PAPERS_SQL = """
WITH paper AS MATERIALIZED (
    SELECT pl_name, pl_refname, min(left(extra->>'releasedate', 10)) AS released,
           coalesce(min(pl_pubdate), '') AS published,
           bool_or(soltype = 'Published Confirmed') AS confirms,
           coalesce(bool_or(default_flag = 1), false) AS is_default
    FROM raw_ps
    WHERE ingest_run_id = (SELECT ingest_run_id FROM source_assertion WHERE source = 'ps' LIMIT 1)
      AND soltype IN ('Published Confirmed', 'Published Candidate')
      AND pl_name IS NOT NULL AND pl_refname IS NOT NULL AND extra->>'releasedate' <> ''
    GROUP BY pl_name, pl_refname
),
span AS (
    SELECT max(released) AS newest, (max(released)::date - %(days)s + 1)::text AS since FROM paper
),
lately AS (SELECT DISTINCT pl_name FROM paper WHERE released >= (SELECT since FROM span)),
kept AS (
    SELECT p.pl_name, p.pl_refname,
           min(left(p.extra->>'releasedate', 10)) FILTER (WHERE p.extra->>'releasedate' <> '')
               AS dated,
           min(r.finished_at AT TIME ZONE 'UTC')::date::text AS seen,
           min(min(r.finished_at AT TIME ZONE 'UTC')
               FILTER (WHERE p.soltype = 'Published Confirmed'))
               OVER (PARTITION BY p.pl_name)::date::text AS listed
    FROM raw_ps p JOIN lately USING (pl_name) JOIN ingest_run r USING (ingest_run_id)
    WHERE r.status = 'ok' AND p.soltype IN ('Published Confirmed', 'Published Candidate')
    GROUP BY p.pl_name, p.pl_refname
)
SELECT p.pl_name, p.pl_refname, least(k.dated, k.seen) AS released, k.seen < k.dated AS corrected,
       p.published, p.confirms, p.is_default, k.listed, span.newest, span.since
FROM paper p JOIN kept k USING (pl_name, pl_refname) CROSS JOIN span
"""

# In the order in which they were written: of the sets of values that one paper gives for a planet,
# the one NASA made its default comes last (identity/assertions.py).
_CLAIMS_SQL = f"""
SELECT sa.source_key AS planet, sa.source_ref AS ref, sa.candidate_id, sa.attribute, sa.value,
       sa.err_plus, sa.err_minus, sa.qualifier,
       sa.attribute = ANY(%(numbers)s) AND (sa.qualifier IS NULL OR sa.qualifier = 'msini')
           AND ({number_set_aside()}) IS NULL AS counts
FROM source_assertion sa
WHERE sa.source = 'ps' AND sa.source_key = ANY(%(planets)s) AND sa.candidate_id IS NOT NULL
ORDER BY sa.assertion_id
"""


def solutions(values: Iterable[Decimal]) -> dict[str, Any] | None:
    """How many different numbers one paper gives for one thing, and from where to where they go;
    None when it is one."""
    different: list[Decimal] = []
    for value in sorted(values):
        if not different or value / different[-1] - 1 >= CHANGED:
            different.append(value)
    if len(different) < 2:
        return None
    return {"n": len(different), "low": _f(different[0]), "high": _f(different[-1])}


def _one_of(claims: list[dict[str, Any]]) -> dict[str, Any]:
    """What a paper says of one number: the last of its claims, and how many like it there are."""
    *_, shown = claims
    return {**shown, "solutions": solutions(
        c["value"] for c in claims if c["qualifier"] == shown["qualifier"])}


def _said(number: dict[str, Any]) -> dict[str, Any]:
    return {**{key: _f(number[key]) for key in ("value", "err_plus", "err_minus")},
            "solutions": number["solutions"]}


def _cited(paper: Paper) -> dict[str, Any]:
    """``published`` is the month, and tells two papers of one name apart: "Dalal et al. 2024" is
    one of July and one of November."""
    return {"paper": _clean_ref(paper.ref), "paper_url": _ref_url(paper.ref),
            "published": paper.published}


def _about(paper: Paper) -> dict[str, Any]:
    return {"candidate_id": paper.candidate_id, "name": paper.planet, "released": paper.released,
            "corrected": paper.corrected, **_cited(paper)}


def _sigma(now: tuple[str, dict[str, Any]], before: tuple[str, dict[str, Any]]) -> float | None:
    found = tension((Claim(n["value"], n["err_plus"], n["err_minus"], ref)
                     for ref, n in (now, before)), threshold=0)
    return found.sigma if found else None


def _latest(papers: list[Paper]) -> Paper:
    return max(papers, key=lambda p: (p.published, p.released))


def news(papers: Iterable[Paper], since: str, listed: Mapping[str, str] | None = None,
         ) -> dict[str, list[dict[str, Any]]]:
    """What the papers released from ``since`` on brought, each list from the newest on. ``listed``
    has the day by which a planet was confirmed, whatever became of the paper that did it."""
    of_planet: dict[str, list[Paper]] = defaultdict(list)
    for paper in sorted(papers, key=lambda p: (p.released, p.published, p.ref)):
        of_planet[paper.planet].append(paper)
    changed, first, new = [], [], []
    for planet, known in of_planet.items():
        joined = min((p.released for p in known if p.confirms), default=None)
        if joined is None:
            continue
        if min(joined, (listed or {}).get(planet, joined)) >= since:
            debut = [p for p in known if p.released == joined and p.confirms]
            paper = next((p for p in debut if p.is_default), debut[-1])
            new.append({**_about(paper), "also": [_cited(p) for p in debut if p is not paper],
                        "numbers": {attribute: {**_said(n), "qualifier": n["qualifier"]}
                                    for attribute, n in paper.numbers.items()}})
        for i, paper in enumerate(known):
            if paper.released < since or paper.released <= joined:
                continue
            for attribute, now in paper.numbers.items():
                had = [p for p in known[:i] if attribute in p.numbers]
                like = [p for p in had if p.numbers[attribute]["qualifier"] == now["qualifier"]]
                if now["qualifier"] == "msini" and len(like) < len(had):
                    continue  # its mass is known
                row = {**_about(paper), "attribute": attribute, **_said(now),
                       "qualifier": now["qualifier"]}
                if not like:
                    least = _latest(had) if had else None
                    first.append({**row, "minimum": least and {
                        **_said(least.numbers[attribute]), **_cited(least)}})
                    continue
                last = _latest(like)
                before = last.numbers[attribute]
                change = float(now["value"] / before["value"]) - 1
                if last.published > paper.published or abs(change) < CHANGED:
                    continue
                changed.append({
                    **row, "before": {**_said(before), **_cited(last)},
                    "change_pct": round(100 * change, 1),
                    "sigma": _sigma((paper.ref, now), (last.ref, before)),
                })
    for rows in (changed, first, new):
        rows.sort(key=lambda r: (r["paper"] or "", r["name"]))
        rows.sort(key=lambda r: r["released"], reverse=True)
    return {"changed": changed, "first": first, "new": new}


def no_papers() -> dict[str, Any]:
    """The answer as long as no pull has brought the days of release: none did before 2026-12-22."""
    return {"as_of": None, "since": None, "changed": [], "first": [], "new": []}


def latest_papers(db: psycopg.Connection, days: int = DAYS) -> dict[str, Any]:
    """``{"as_of", "since", "changed", "first", "new"}``: the newest day of release, the first of
    the ``days`` that end with it, and the three lists of ``news``."""
    with db.cursor() as cur:
        cur.execute(_PAPERS_SQL, {"days": days})
        listed = cur.fetchall()
        if not listed:
            return no_papers()
        cur.execute(_CLAIMS_SQL, {"planets": sorted({p["pl_name"] for p in listed}),
                                  "numbers": list(NUMBERS)})
        sets: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = defaultdict(
            lambda: defaultdict(list))
        candidate: dict[str, int] = {}
        for claim in cur.fetchall():
            candidate[claim["planet"]] = claim["candidate_id"]
            value = _num(claim["value"]) if claim["counts"] else None
            if value is not None and value > 0:
                sets[claim["planet"], claim["ref"]][claim["attribute"]].append(
                    {**claim, "value": Decimal(value)})
    since = listed[0]["since"]
    found = news(
        (Paper(p["pl_name"], p["pl_refname"], p["released"], p["corrected"], p["published"],
               p["confirms"], p["is_default"], candidate[p["pl_name"]],
               {attribute: _one_of(claims)
                for attribute, claims in sets[p["pl_name"], p["pl_refname"]].items()})
         for p in listed if p["pl_name"] in candidate),
        since, {p["pl_name"]: p["listed"] for p in listed if p["listed"]})
    planets = planets_of(db, sorted({r["candidate_id"] for rows in found.values() for r in rows}))
    for rows in found.values():
        for row in rows:
            planet = planets[row["candidate_id"]]
            row["name"], row["preferred_id"] = planet["name"], planet["preferred_id"]
    return {"as_of": listed[0]["newest"], "since": since, **found}


def of_planet(papers: dict[str, Any] | None, name: str) -> dict[str, Any] | None:
    """What of it is about one planet, by the name its page has; None when nothing is."""
    if papers is None:
        return None
    rows = {kind: [r for r in papers[kind] if r["name"] == name] for kind in KINDS}
    return {**papers, **rows} if any(rows.values()) else None


def in_short(papers: dict[str, Any]) -> dict[str, Any]:
    """The same in a few lines, for the landing page: how much there is of it, and the planets whose
    numbers moved the most, each by its largest step."""
    steps = sorted(papers["changed"], reverse=True,
                   key=lambda r: abs(math.log(r["value"] / r["before"]["value"])))
    largest = {r["candidate_id"]: r for r in reversed(steps)}
    return {
        "as_of": papers["as_of"], "since": papers["since"],
        "changed": len(papers["changed"]),
        "changed_planets": len(largest),
        "unexplained": sum((r["sigma"] or 0) >= SURE for r in papers["changed"]),
        "first": len(papers["first"]),
        "new": len(papers["new"]),
        "largest": [r for r in steps if largest[r["candidate_id"]] is r][:LARGEST_SHOWN],
    }
