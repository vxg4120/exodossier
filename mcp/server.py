"""ExoDossier MCP server — the agent-native window on the exoplanet conflict graph.

A read-only Model Context Protocol server exposing the same identity-graph + conflict queries as
the HTTP API (it imports ``api.queries``, so the API, the web catalog and the agent tools can never
disagree). It surfaces where the archives disagree, with provenance, and it does not adjudicate or
confirm.

Tools (all read-only):
  * catalog_stats()                    -> graph totals + cross-source conflict counts
  * search_targets(query)              -> the planets a TIC/TOI/CTOI/KOI/name/host finds
  * resolve_target(id)                 -> identity + full crosswalk + who-says-what + conflict flags
  * target_conflicts(id)               -> just the conflicting attributes for one target
  * list_conflicts(type, limit, q)     -> a page of the disposition|radius|period|teff conflicts,
                                          on request those that the margins do not explain
  * new_papers(kind, limit)            -> what the papers of the last three months changed, gave
                                          first, or added to the planets
  * roman_coverage()                   -> what the Roman Space Telescope has imaged of the catalog
  * roman_targets(kind, limit)         -> the catalogued stars it has imaged, most exposures first
  * roman_exposures(id, limit)         -> the public Roman files one target's host star falls in

A row that names a planet carries two ids. ``preferred_id`` ("TOI-700 d") is the one to keep:
``candidate_id`` is the row's number, which the nightly rebuild hands to another planet.

Run (stdio transport):  .venv/bin/python mcp/server.py
See mcp/README.md for client wiring and a sample agent query.

Note on the directory name: this file lives in a ``mcp/`` directory that is intentionally NOT a
Python package (no __init__.py), so it never shadows the installed ``mcp`` SDK. It appends the repo
root to ``sys.path`` to import the shared ``api``/``common`` modules.
"""

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.append(str(_REPO_ROOT))

from collections.abc import Iterator  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from typing import Any  # noqa: E402

import psycopg  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from api import papers, queries, roman  # noqa: E402
from common.db import get_conn  # noqa: E402

mcp = FastMCP("exodossier")


@contextmanager
def _ro_db() -> Iterator[psycopg.Connection]:
    """A per-call read-only connection to the exo identity graph (never writes; never touches the
    Wave-2 light-curve tables)."""
    conn = get_conn()
    try:
        conn.row_factory = dict_row
        conn.read_only = True
        # one snapshot per call: a rebuild that commits meanwhile must not put two graphs in one
        # answer
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.execute("SET LOCAL jit = off")  # it costs more than it saves here: see api/deps.py
        yield conn
    finally:
        conn.close()


@mcp.tool()
def catalog_stats() -> dict[str, Any]:
    """Graph totals (stars, candidates, crosswalk identifiers, source assertions) and the
    cross-source conflict counts (disposition, the dramatic FALSE_POSITIVE vs CONFIRMED or
    KNOWN_PLANET kind, radius, period, Teff),
    plus the ingestion ledger."""
    with _ro_db() as db:
        return queries.catalog_stats(db)


MAX_LIMIT = 200  # the HTTP API's cap; a negative or huge value used to reach SQL as-is


def _bad_argument(name: str, value: Any, expected: str) -> dict[str, Any]:
    return {"error": "bad_argument", "message": f"{name}={value!r}; expected {expected}"}


def _bad_page(limit: Any, offset: Any) -> dict[str, Any] | None:
    if not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        return _bad_argument("limit", limit, f"an integer from 1 to {MAX_LIMIT}")
    if not isinstance(offset, int) or not 0 <= offset <= 1_000_000:
        return _bad_argument("offset", offset, "an integer from 0 to 1,000,000")
    return None


@mcp.tool()
def search_targets(query: str, limit: int = 25) -> dict[str, Any]:
    """The planets and candidates that a TIC / TOI / CTOI / KOI number, a planet name or a host name
    finds, one row each, exact matches first. Names and numbers are read the way people write them
    ("Kepler-452b", "TOI-700.01", "KOI-752.01", "51 Pegasi b", "Poltergeist"). A star finds every
    candidate it hosts. ``preferred_id`` is the id to keep and to pass on, and ``found_as`` the name
    that matched when the row shows another; it is the star's when ``found_as_host`` is true.
    Returns ``{query, count, results}``."""
    if not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        return _bad_argument("limit", limit, f"an integer from 1 to {MAX_LIMIT}")
    with _ro_db() as db:
        results = queries.search_targets(db, query, limit)
    return {"query": query, "count": len(results), "results": results}


@mcp.tool()
def resolve_target(id: str | int) -> dict[str, Any]:
    """The full target dossier for one candidate: canonical identity, the complete
    TIC/TOI/CTOI/KOI/Gaia crosswalk, every source assertion grouped by attribute (the who-says-what
    table), which attributes disagree across sources, and the resolved/canonical value where the
    graph has one. A claim that says nothing another source could contradict is ``set_aside`` and
    never counts as a disagreement: ``solution_label`` (the Archive's label for one set of values
    of a planet it lists as confirmed), ``community_report`` (the "candidate" of ExoFOP's community
    list, where any list says more), ``superseded_table`` (copied from a KOI table NASA has
    replaced), ``tess_default`` (the 5,780 K the TOI lists fill in for a star they have no
    temperature for) or ``larger_than_sun`` (a radius no planet has). ``not_in_planet_tables`` is
    true when only the Kepler KOI table calls it a planet. ``same_signal`` lists the candidates of
    other stars within 2 arcseconds with the same period, which are probably the same dip listed
    twice.
    A claim's ``err_plus`` and ``err_minus`` are its published margin, how much larger and how much
    smaller the value can be, null where the source gives none. An attribute's ``tension`` is the
    two values, by different references, that fit together least and how many ``sigma`` they are
    apart: from 3 on, the margins do not explain the difference.
    A claim's ``qualifier`` says when it is not a plain measurement: ``calculated``
    (the Archive estimated a radius from the mass, or a mass from the radius), ``msini`` (a minimum
    mass), ``upper_limit`` or ``lower_limit``; such a claim never counts as a disagreement.
    ``candidate.qualifiers`` and ``star.qualifiers`` say the same of the resolved values, by
    attribute: a value listed there is not a measurement. ``roman`` is what the Roman Space
    Telescope has imaged of the host, or null.

    ``id`` is a preferred_id or any other identifier, as people write it (a planet name, TOI, CTOI,
    KOI, TIC or KIC number, or a host name, which opens the star's first candidate). A candidate_id
    works too, as a number or as text, but only until the next nightly rebuild."""
    with _ro_db() as db:
        target = queries.resolve_target(db, id)
    if target is None:
        return {"error": "not_found", "message": f"No target resolves for {id!r}"}
    return target


@mcp.tool()
def target_conflicts(id: str | int) -> dict[str, Any]:
    """Answer 'does anyone disagree about this target?' — just the conflicting attributes for one
    target, each with the per-source claims. ``id`` is what ``resolve_target`` takes."""
    with _ro_db() as db:
        result = queries.target_conflicts(db, id)
    if result is None:
        return {"error": "not_found", "message": f"No target resolves for {id!r}"}
    return result


@mcp.tool()
def list_conflicts(
    type: str = "disposition", limit: int = 25, offset: int = 0, q: str = "",
    dramatic: bool = False, min_sigma: float = 0,
) -> dict[str, Any]:
    """A page of the browsable conflict corpus. ``type`` is one of disposition | radius | period |
    teff. A disposition conflict is a candidate the catalogs judge differently: CONFIRMED or
    KNOWN_PLANET (one verdict, two names), CONTROVERSIAL (NASA lists it, and marks that papers have
    questioned it), CANDIDATE, AMBIGUOUS or FALSE_POSITIVE. Each row deep-links to a target via its
    preferred_id. Returns ``{type, rows, total, limit, offset}``.
    ``q`` keeps the planets and hosts that go by it: any part of a name, or the beginning of a TOI,
    CTOI, KOI, TIC, KIC, HD, HIP or Gaia number. ``dramatic`` keeps the disposition rows where a
    false positive in one catalog is a confirmed or known planet in another. ``min_sigma`` keeps the
    rows of the other lists whose ``tension`` is at least that. ``tension`` is the two values, by
    different references, that fit together least, each with its published margin, and how many
    ``sigma`` they are apart: from 3 on, the margins do not explain the disagreement. They need not
    be the ends of ``min`` to ``max``; null when no two of the values that are too far apart have
    margins. ``total`` counts the rows these keep and ``unfiltered_total`` the whole list. In a
    period row, ``times`` is how many of the shortest period the longest is, when every source gives
    a whole number of the shortest: TESS lists such a multiple when it saw too few transits to tell.
    ``resolved_value`` is what the dossier shows first; where ``resolved_qualifier`` calls it a
    limit, it can lie outside ``min`` to ``max``, which is the range of what the sources
    measured."""
    if type not in queries.CONFLICT_TYPES:
        return {
            "error": "bad_type",
            "message": f"unknown conflict type {type!r}",
            "valid_types": list(queries.CONFLICT_TYPES),
        }
    refused = _bad_page(limit, offset)
    if refused:
        return refused
    if dramatic and type != "disposition":
        return _bad_argument("dramatic", dramatic, "false: only the disposition list has the kind")
    if not 0 <= min_sigma <= 1000:
        return _bad_argument("min_sigma", min_sigma, "a number from 0 to 1000")
    if min_sigma and type == "disposition":
        return _bad_argument("min_sigma", min_sigma, "0: a verdict has no margin")
    with _ro_db() as db:
        return queries.list_conflicts(db, type, limit, offset, q, dramatic, min_sigma)


@mcp.tool()
def new_papers(kind: str = "changed", limit: int = 25, offset: int = 0) -> dict[str, Any]:
    """What the papers that NASA's Exoplanet Archive took in over three months say of the planets,
    the newest first. ``kind`` is changed (a number that is 1 % or more away from the one in the
    latest of the planet's earlier papers, which is ``before``) | first (a number that the archive
    has from no earlier paper, though this one may have taken it from another; ``minimum`` is what
    was known of a mass when that was only the least it can be) |
    new (a planet that no paper confirmed before, with the ``numbers`` of the one that did, and
    ``also`` the others of that day). The numbers are ``planet_radius_re`` and ``planet_mass_me`` in
    Earth's and ``period_days``; limits are left out, and a ``qualifier`` of ``msini`` makes a mass
    a minimum mass. ``solutions`` is null, or says how many different numbers the paper gives and
    from where to where they go. ``released`` is the day on which the archive had the paper for that
    planet; when it is ``corrected``, the archive has given the entry a new day since, and it was
    there by ``released``. ``published`` is the month the paper came out, which can be years before.
    ``sigma`` is how far apart the two numbers are by their margins, null when one has none: from 3
    on, the margins do not explain the change. The newer number is not the better one, and the
    archive may go on showing the other.
    Returns ``{kind, as_of, since, rows, total, limit, offset}``: the rows are of the papers
    released from ``since`` to ``as_of``, both null as long as the graph lacks the days."""
    if kind not in papers.KINDS:
        return {"error": "bad_kind", "message": f"unknown kind {kind!r}",
                "valid_kinds": list(papers.KINDS)}
    refused = _bad_page(limit, offset)
    if refused:
        return refused
    with _ro_db() as db:
        found = papers.latest_papers(db)
    rows = found[kind]
    return {"kind": kind, "as_of": found["as_of"], "since": found["since"],
            "rows": rows[offset:offset + limit], "total": len(rows), "limit": limit,
            "offset": offset}


@mcp.tool()
def roman_coverage() -> dict[str, Any]:
    """What the Nancy Grace Roman Space Telescope has imaged of this catalog so far: the public
    calibrated exposures at MAST, how many catalogued stars, planet hosts and microlensing planets
    fall inside at least one, every observing program behind them with its id, the mission's
    planned dates, and any planet the NASA Exoplanet Archive credits to Roman
    (``discoveries``)."""
    with _ro_db() as db:
        return roman.summary(db)


@mcp.tool()
def roman_targets(kind: str = "planets", limit: int = 25, offset: int = 0) -> dict[str, Any]:
    """The catalogued host stars that fall inside public Roman exposures, most exposures first.
    ``kind`` is planets (hosts of confirmed, known or controversial planets) | microlensing |
    candidates | all. Returns
    ``{kind, rows, total, limit, offset}``."""
    if kind not in roman.KINDS:
        return {"error": "bad_kind", "message": f"unknown kind {kind!r}",
                "valid_kinds": list(roman.KINDS)}
    refused = _bad_page(limit, offset)
    if refused:
        return refused
    with _ro_db() as db:
        return roman.targets(db, kind, limit, offset)


@mcp.tool()
def roman_exposures(id: str | int, limit: int = 25, offset: int = 0) -> dict[str, Any]:
    """The public Roman files whose detector contains one target's host star, newest first: the
    file set to ask MAST for, the detector, filter, start time, exposure time and program. ``id``
    is what ``resolve_target`` takes; ``total`` is 0 for a star Roman has not imaged."""
    refused = _bad_page(limit, offset)
    if refused:
        return refused
    with _ro_db() as db:
        found = roman.exposures(db, str(id), limit, offset)
    if found is None:
        return {"error": "not_found", "message": f"No target resolves for {id!r}"}
    return found


if __name__ == "__main__":
    mcp.run()
