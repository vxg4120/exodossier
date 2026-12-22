"""What the papers that NASA's archive took in lately say of its planets.

NASA's per-publication table (``ps``) has the day on which the archive released each set of
values. Most weeks bring a few papers on planets that were on the list already, and the site
showed only what came of it: in November 2026 the mass of K2-105 b went from 15.4 to 5.0 Earth
masses, and its page had no word on when, or that it was news.

* A paper is **released** on the first day on which the archive had it for that planet. Another
  set of values out of the same paper is no news. A set that the archive corrects gets a new day.
* A planet is **new** when no paper confirmed it before that day.
* A number of a planet that was known has **changed** when it is 1 % or more away from the one in
  the latest paper that the archive had. The archive also catches up on old papers: one that came
  out before the paper it would be compared to is no news. A minimum mass is compared to a minimum
  mass, and a mass to a mass: the step from one to the other is no change of mind.
* It is the **first** one when no earlier paper has that number, of either kind.
* A limit, and what identity/disagree.py sets aside, is not a number here.

``sigma`` is how far apart the two are by their margins, as in the conflict lists.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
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
    published: str
    confirms: bool
    is_default: bool  # NASA shows its numbers first
    candidate_id: int
    numbers: dict[str, dict[str, Any]]


# Every paper on each planet that has one of the last ``days`` days, counted back from the newest
# release: the archive releases on Thursdays, and none for some weeks at the end of a year.
_PAPERS_SQL = """
WITH paper AS MATERIALIZED (
    SELECT pl_name, pl_refname, min(left(extra->>'releasedate', 10)) AS released,
           coalesce(min(pl_pubdate), '') AS published,
           bool_or(soltype = 'Published Confirmed') AS confirms,
           coalesce(bool_or(default_flag = 1), false) AS is_default
    FROM raw_ps
    WHERE ingest_run_id = (SELECT max(p.ingest_run_id) FROM raw_ps p
                           JOIN ingest_run r USING (ingest_run_id) WHERE r.status = 'ok')
      AND soltype IN ('Published Confirmed', 'Published Candidate')
      AND pl_name IS NOT NULL AND pl_refname IS NOT NULL AND extra->>'releasedate' <> ''
    GROUP BY pl_name, pl_refname
),
span AS (
    SELECT max(released) AS newest, (max(released)::date - %(days)s + 1)::text AS since FROM paper
),
lately AS (SELECT DISTINCT pl_name FROM paper WHERE released >= (SELECT since FROM span))
SELECT p.*, span.newest, span.since FROM paper p JOIN lately USING (pl_name) CROSS JOIN span
"""

# In the order in which they were written: of the sets of values that one paper gives for a planet,
# the one NASA made its default comes last (identity/assertions.py).
_CLAIMS_SQL = f"""
SELECT sa.source_key AS planet, sa.source_ref AS ref, sa.candidate_id, sa.attribute, sa.value,
       sa.err_plus, sa.err_minus, sa.qualifier
FROM source_assertion sa
WHERE sa.source = 'ps' AND sa.source_key = ANY(%(planets)s) AND sa.attribute = ANY(%(numbers)s)
  AND (sa.qualifier IS NULL OR sa.qualifier = 'msini') AND ({number_set_aside()}) IS NULL
ORDER BY sa.assertion_id
"""


def _said(number: dict[str, Any]) -> dict[str, Any]:
    return {key: _f(number[key]) for key in ("value", "err_plus", "err_minus")}


def _cited(paper: Paper) -> dict[str, Any]:
    """``published`` is the month, and tells two papers of one name apart: "Dalal et al. 2024" is
    one of July and one of November."""
    return {"paper": _clean_ref(paper.ref), "paper_url": _ref_url(paper.ref),
            "published": paper.published}


def _about(paper: Paper) -> dict[str, Any]:
    return {"candidate_id": paper.candidate_id, "name": paper.planet, "released": paper.released,
            **_cited(paper)}


def _sigma(now: tuple[str, dict[str, Any]], before: tuple[str, dict[str, Any]]) -> float | None:
    found = tension((Claim(n["value"], n["err_plus"], n["err_minus"], ref)
                     for ref, n in (now, before)), threshold=0)
    return found.sigma if found else None


def news(papers: Iterable[Paper], since: str) -> dict[str, list[dict[str, Any]]]:
    """What the papers released from ``since`` on brought, each list from the newest on."""
    of_planet: dict[str, list[Paper]] = defaultdict(list)
    for paper in sorted(papers, key=lambda p: (p.released, p.published, p.ref)):
        of_planet[paper.planet].append(paper)
    changed, first, new = [], [], []
    for known in of_planet.values():
        joined = min((p.released for p in known if p.confirms), default=None)
        if joined is None:
            continue
        if joined >= since:
            debut = [p for p in known if p.released == joined and p.confirms]
            paper = next((p for p in debut if p.is_default), debut[-1])
            new.append({**_about(paper), "numbers": {
                attribute: {**_said(n), "qualifier": n["qualifier"]}
                for attribute, n in paper.numbers.items()}})
        for i, paper in enumerate(known):
            if paper.released < since or paper.released <= joined:
                continue
            for attribute, now in paper.numbers.items():
                row = {**_about(paper), "attribute": attribute, **_said(now),
                       "qualifier": now["qualifier"]}
                had = [p for p in known[:i] if attribute in p.numbers]
                if not had:
                    first.append(row)
                    continue
                like = [p for p in had if p.numbers[attribute]["qualifier"] == now["qualifier"]]
                if not like:
                    continue
                last = max(like, key=lambda p: p.published)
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
        given: dict[tuple[str, str], dict[str, dict[str, Any]]] = defaultdict(dict)
        candidate: dict[str, int] = {}
        for claim in cur.fetchall():
            value = _num(claim["value"])
            if value is not None and value > 0:
                given[claim["planet"], claim["ref"]][claim["attribute"]] = {
                    **claim, "value": Decimal(value)}
                candidate[claim["planet"]] = claim["candidate_id"]
    since = listed[0]["since"]
    found = news((Paper(p["pl_name"], p["pl_refname"], p["released"], p["published"], p["confirms"],
                        p["is_default"], candidate[p["pl_name"]],
                        given[p["pl_name"], p["pl_refname"]])
                  for p in listed if p["pl_name"] in candidate), since)
    planets = planets_of(db, sorted({r["candidate_id"] for rows in found.values() for r in rows}))
    for rows in found.values():
        for row in rows:
            planet = planets[row["candidate_id"]]
            row["name"], row["preferred_id"] = planet["name"], planet["preferred_id"]
    return {"as_of": listed[0]["newest"], "since": since, **found}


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
