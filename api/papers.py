"""What the papers that NASA's archive took in lately say of its planets.

NASA's per-publication table (``ps``) has the day on which the archive released each set of
values. Most weeks bring a few papers on planets that were on the list already, and the site
showed only what came of it: in November 2026 a paper gave pi Men d a year of 123.1 days, where the
one before had 120.3, and its page had both with no word on when, or that it was news.

* A paper is **released** on the first day on which the archive had it for that planet. Another
  set of values out of the same paper is no news. A set that the archive corrects gets a new day,
  so the copies of the table that are kept here have a say too (scripts/prune_snapshots.py: the
  first of every month). A paper that one of them has was there by its day, and is marked
  ``corrected`` when the day before that is not known any more. An entry that changed its reference
  is still the same paper: NASA does that when a preprint comes out in a journal.
* A planet is **new** when no paper confirmed it before that day.
* A number of a planet that the archive had has **changed** when it is 1 % or more away from the
  one in the latest paper before. The archive also catches up on old papers: one that came out
  before the paper it would be compared to is no news. A paper came out in the first month that is
  known for it: NASA replaces the month of a preprint with that of the journal, and a step that was
  listed would be gone.
* It is the **first** one when the archive has that number from no earlier paper. That is the
  archive's first, not the world's: the mass of HIP 67522 b is listed under a paper of 2026 that
  took it from one of 2024.
* A minimum mass is compared to a minimum mass, and a mass to a mass. The first mass of a planet of
  which only the ``minimum`` was known is a first number; a minimum mass of a planet whose mass is
  known is no news.
* A limit, and what identity/disagree.py sets aside, is not a number here.
* A paper can give several ``solutions``, mostly for a planet found by microlensing. The one that
  NASA shows stands for it, with how many there are.

``sigma`` is how far apart the two are by their margins, as in the conflict lists.
"""

from __future__ import annotations

import re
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
    published: str  # the month NASA gives today
    came_out: str  # the first month it gave
    confirms: bool
    is_default: bool  # NASA shows its numbers first
    candidate_id: int
    numbers: dict[str, dict[str, Any]]
    redated: str = ""  # the day NASA gives today: a new one, when it has corrected a number


# Every paper on each planet that has one of the last ``days`` days, counted back from the newest
# release: the archive releases on Thursdays, and none for some weeks at the end of a year. They are
# read from the pull that the graph was built from: the numbers of a newer one are not there yet.
# The copies before it can have papers that it has no more (``gone``).
_PAPERS_SQL = """
WITH pull AS (SELECT ingest_run_id FROM source_assertion WHERE source = 'ps' LIMIT 1),
paper AS MATERIALIZED (
    SELECT pl_name, pl_refname, min(left(extra->>'releasedate', 10)) AS released,
           coalesce(min(left(pl_pubdate, 7)), '') AS published,
           bool_or(soltype = 'Published Confirmed') AS confirms,
           coalesce(bool_or(default_flag = 1), false) AS is_default
    FROM raw_ps
    WHERE ingest_run_id = (SELECT ingest_run_id FROM pull)
      AND soltype IN ('Published Confirmed', 'Published Candidate')
      AND pl_name IS NOT NULL AND pl_refname IS NOT NULL AND extra->>'releasedate' <> ''
    GROUP BY pl_name, pl_refname
),
span AS (
    SELECT max(released) AS newest, (max(released)::date - %(days)s + 1)::text AS since FROM paper
),
lately AS (SELECT DISTINCT pl_name FROM paper WHERE released >= (SELECT since FROM span)),
copies AS (
    SELECT p.pl_name, p.pl_refname, p.soltype, r.finished_at,
           nullif(left(p.extra->>'releasedate', 10), '') AS dated,
           nullif(left(p.pl_pubdate, 7), '') AS month,  -- some of 2014 to 2018 have a day too
           (r.finished_at AT TIME ZONE 'UTC')::date::text AS seen
    FROM raw_ps p JOIN lately USING (pl_name) JOIN ingest_run r USING (ingest_run_id)
    WHERE r.status = 'ok' AND p.ingest_run_id <= (SELECT ingest_run_id FROM pull)
      AND p.soltype IN ('Published Confirmed', 'Published Candidate') AND p.pl_refname IS NOT NULL
),
kept AS (
    SELECT pl_name, pl_refname, min(dated) AS dated, max(dated) AS redated,
           min(least(dated, seen)) AS released,
           min(least(dated, seen)) FILTER (WHERE soltype = 'Published Confirmed') AS listed,
           coalesce(min(month), '') AS came_out,
           min(finished_at) AS first_copy, max(finished_at) AS last_copy
    FROM copies GROUP BY pl_name, pl_refname
)
SELECT k.*, p.pl_name IS NULL AS gone, p.published, p.confirms, p.is_default,
       span.newest, span.since
FROM kept k LEFT JOIN paper p USING (pl_name, pl_refname) CROSS JOIN span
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
    one of July and one of November. It is the year alone where NASA gives 2008-00."""
    return {"paper": _clean_ref(paper.ref), "paper_url": _ref_url(paper.ref),
            "published": paper.published.removesuffix("-00")}


def _about(paper: Paper) -> dict[str, Any]:
    return {"candidate_id": paper.candidate_id, "name": paper.planet, "released": paper.released,
            "corrected": paper.corrected,
            "redated": paper.redated if paper.redated > paper.released else None, **_cited(paper)}


def _sigma(now: tuple[str, dict[str, Any]], before: tuple[str, dict[str, Any]]) -> float | None:
    found = tension((Claim(n["value"], n["err_plus"], n["err_minus"], ref)
                     for ref, n in (now, before)), threshold=0)
    return found.sigma if found else None


def _latest(papers: list[Paper]) -> Paper:
    return max(papers, key=lambda p: (p.came_out, p.released))


def _same_paper(old: str, new: str) -> bool:
    """Whether the reference ``new`` can stand for the paper that ``old`` stood for: a preprint of
    December comes out in a journal of the next year."""
    (who, year), (who_now, year_now) = (
        re.fullmatch(r"(.*?)\s*(\d{4})?", _clean_ref(ref) or "").groups() for ref in (old, new))
    return who == who_now and int(year_now or 0) - int(year or 0) in (0, 1)


def _with_their_past(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The papers of one planet that NASA's table has, each with the days and the month of the entry
    whose place it took: one of the same authors that was gone when it came. Two that both fit stay
    as they are."""
    there = [dict(row) for row in rows if not row["gone"]]
    for old in (row for row in rows if row["gone"]):
        fit = [new for new in there if new["first_copy"] > old["last_copy"]
               and _same_paper(old["pl_refname"], new["pl_refname"])]
        if len(fit) == 1:
            for day in ("dated", "released", "came_out"):
                fit[0][day] = min(filter(None, (fit[0][day], old[day])), default="")
    return there


def news(papers: Iterable[Paper], since: str, listed: Mapping[str, str] | None = None,
         ) -> dict[str, list[dict[str, Any]]]:
    """What the papers released from ``since`` on brought, each list from the newest on. ``listed``
    has the day by which a planet was confirmed, whatever became of the paper that did it."""
    of_planet: dict[str, list[Paper]] = defaultdict(list)
    for paper in sorted(papers, key=lambda p: (p.released, p.came_out, p.ref)):
        of_planet[paper.planet].append(paper)
    changed, first, new = [], [], []
    for planet, known in of_planet.items():
        debut_day = min((p.released for p in known if p.confirms), default=None)
        if debut_day is None:
            continue
        # by that day the planet was there, and what a paper says of it from then on is news
        joined = min(debut_day, (listed or {}).get(planet, debut_day))
        if joined >= since:
            joined = debut_day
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
                if last.came_out > paper.came_out or abs(change) < CHANGED:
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
    entries: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with db.cursor() as cur:
        cur.execute(_PAPERS_SQL, {"days": days})
        rows = cur.fetchall()
        if not rows:
            return no_papers()
        for row in rows:
            entries[row["pl_name"]].append(row)
        cur.execute(_CLAIMS_SQL, {"planets": sorted(entries), "numbers": list(NUMBERS)})
        sets: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = defaultdict(
            lambda: defaultdict(list))
        candidate: dict[str, int] = {}
        for claim in cur.fetchall():
            candidate[claim["planet"]] = claim["candidate_id"]
            value = _num(claim["value"]) if claim["counts"] else None
            if value is not None and value > 0:
                sets[claim["planet"], claim["ref"]][claim["attribute"]].append(
                    {**claim, "value": Decimal(value)})
    newest, since = rows[0]["newest"], rows[0]["since"]
    listed: dict[str, str] = {}
    for row in rows:
        if row["listed"]:
            listed[row["pl_name"]] = min(row["listed"], listed.get(row["pl_name"], row["listed"]))
    found = news(
        (Paper(planet, p["pl_refname"], p["released"], p["released"] < p["dated"], p["published"],
               p["came_out"], p["confirms"], p["is_default"], candidate[planet],
               {attribute: _one_of(claims)
                for attribute, claims in sets[planet, p["pl_refname"]].items()}, p["redated"])
         for planet, known in entries.items() if planet in candidate
         for p in _with_their_past(known)),
        since, listed)
    planets = planets_of(db, sorted({r["candidate_id"] for rows in found.values() for r in rows}))
    for rows in found.values():
        for row in rows:
            planet = planets[row["candidate_id"]]
            row["name"], row["preferred_id"] = planet["name"], planet["preferred_id"]
    return {"as_of": newest, "since": since, **found}


def of_planet(papers: dict[str, Any] | None, name: str) -> dict[str, Any] | None:
    """What of it is about one planet, by the name its page has; None when nothing is."""
    if papers is None:
        return None
    rows = {kind: [r for r in papers[kind] if r["name"] == name] for kind in KINDS}
    return {**papers, **rows} if any(rows.values()) else None


def in_short(papers: dict[str, Any]) -> dict[str, Any]:
    """The same in a few lines, for the landing page: how much there is of it, and the planets whose
    numbers moved the most in percent, each by its largest step."""
    steps = sorted(papers["changed"], key=lambda r: abs(r["change_pct"]), reverse=True)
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
