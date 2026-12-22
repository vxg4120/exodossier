"""The planets people search for by name, and what each archive says about them.

Searches for these planets go to NASA, Wikipedia and the news. What ExoDossier adds is the side
by side: what the NASA Exoplanet Archive's planet tables (composite and per publication), NASA's
TOI table, ExoFOP and the Kepler KOI table each assert about the planet, and where they disagree.

``FAMOUS`` is the one list (NASA ``pl_name`` spellings, each with the spellings people search
for). Each name is resolved at run time through the same resolver as /target/{id}; a name that
does not resolve is left out of the payload and named under ``missing``, never filled in. The
payload (GET /api/planets/famous, the /planets page's prerender) is read in two statements
(``api.queries.resolve_names`` and ``api.queries.head_facts_for``), cached, and dropped on a
graph rebuild like the page heads (api/graph_stamp.py).
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from api import graph_stamp
from api.entity_head import (
    _CONFLICT_WORD,
    AUTHOR_ID,
    HeadCache,
    _families,
    _join,
    _measured,
    _num,
    fmt,
    target_path,
)

log = logging.getLogger("api.famous")

# (NASA pl_name, the spellings people search for)
FAMOUS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Kepler-452 b", ("Kepler-452b", "Kepler 452b")),
    ("K2-18 b", ("K2-18b", "K2 18b")),
    ("Kepler-22 b", ("Kepler-22b", "Kepler 22b")),
    ("Proxima Cen b", ("Proxima b", "Proxima Centauri b")),
    ("Kepler-186 f", ("Kepler-186f", "Kepler 186f")),
    ("Kepler-442 b", ("Kepler-442b", "Kepler 442b")),
    ("TRAPPIST-1 b", ("TRAPPIST-1b",)),
    ("TRAPPIST-1 c", ("TRAPPIST-1c",)),
    ("TRAPPIST-1 d", ("TRAPPIST-1d",)),
    ("TRAPPIST-1 e", ("TRAPPIST-1e",)),
    ("TRAPPIST-1 f", ("TRAPPIST-1f",)),
    ("TRAPPIST-1 g", ("TRAPPIST-1g",)),
    ("TRAPPIST-1 h", ("TRAPPIST-1h",)),
    ("TOI-700 d", ("TOI-700d", "TOI 700 d")),
    ("WASP-39 b", ("WASP-39b",)),
    ("51 Peg b", ("51 Pegasi b", "Dimidium")),
    ("HD 209458 b", ("HD 209458b",)),
    ("HD 189733 b", ("HD 189733b",)),
    ("55 Cnc e", ("55 Cancri e", "Janssen")),
    ("LHS 1140 b", ("LHS 1140b",)),
    ("GJ 1214 b", ("GJ 1214b", "Gliese 1214 b")),
    ("Kepler-16 b", ("Kepler-16b",)),
    ("Kepler-62 f", ("Kepler-62f",)),
    ("LTT 9779 b", ("LTT 9779b",)),
)

PATH = "/planets"


def _radius_range(claims: list[dict]) -> list[float] | None:
    """The lowest and highest radius anybody measured, when they differ: a radius the Archive
    estimated from the mass, or a limit, is not a claim that disagrees with them."""
    values = {v for c in _measured(claims) if c["attribute"] == "planet_radius_re"
              if (v := _num(c["value"])) is not None}
    return [min(values), max(values)] if len(values) >= 2 else None


def entry(facts: dict[str, Any], list_name: str, aliases: tuple[str, ...]) -> dict[str, Any]:
    """One planet of the payload from its head facts (api.queries.head_facts_for). Pure."""
    preferred = facts["preferred_id"] if facts["preferred_id"] is not None else list_name
    return {
        "name": facts["name"],
        "aliases": list(aliases),
        "path": target_path(preferred),
        "host": facts.get("host"),
        "disposition": facts.get("disposition"),
        "radius_re": facts.get("planet_radius_re"),
        # calculated | upper_limit | lower_limit when radius_re is not a measurement
        "radius_qualifier": facts["qualifiers"].get("planet_radius_re"),
        "period_days": facts.get("period_days"),
        "disc_facility": facts.get("disc_facility"),
        "sources": _families(facts["claims"]),
        "conflicts": list(facts["conflict_attributes"]),
        "radius_range": _radius_range(facts["claims"]),
    }


def compute(conn, famous: tuple[tuple[str, tuple[str, ...]], ...] = FAMOUS) -> dict[str, Any]:
    """``{"planets", "missing"}`` for ``famous``, in list order. Two statements, plus one
    resolver call per name that matches no planet name or designation directly."""
    from api.queries import head_facts_for, resolve_names

    names = [name for name, _aliases in famous]
    cids = resolve_names(conn, names)
    facts = head_facts_for(conn, sorted(set(cids.values())))
    planets, missing, seen = [], [], set()
    for name, aliases in famous:
        f = facts.get(cids[name]) if name in cids else None
        if f is None:
            log.warning("famous planet %r does not resolve; left out of /planets", name)
            missing.append(name)
            continue
        if f["eid"] in seen:
            log.warning("famous planet %r resolves to a planet already listed; listed once", name)
            continue
        seen.add(f["eid"])
        planets.append(entry(f, name, aliases))
    return {"planets": planets, "missing": missing}


# ---- the cache -------------------------------------------------------------------------------
# The list is fixed and the graph changes only with the nightly rebuild; one entry, dropped when
# the graph stamp moves. A failure is remembered for FAILURE_TTL_S: requests in that window (and
# those that queued on the lock behind the failed computation) fail at once instead of each
# repeating the connect or statement timeout, the way graph_stamp rate-limits a failed check.

FAMOUS_TTL_S = 6 * 3600.0
FAILURE_TTL_S = 30.0
_KEY = "famous"
famous_cache = HeadCache(ttl_s=FAMOUS_TTL_S, max_entries=1)
_compute_lock = threading.Lock()
_failed: dict[str, Any] = {"at": None, "error": None}


class FamousUnavailable(RuntimeError):
    """The last computation failed less than FAILURE_TTL_S ago; not tried again yet."""


def _forget() -> None:
    famous_cache.clear()
    _failed["at"] = _failed["error"] = None


graph_stamp.graph.on_change(_forget)


def _recent_failure() -> None:
    at = _failed["at"]
    if at is not None and time.monotonic() - at < FAILURE_TTL_S:
        raise FamousUnavailable("the famous planets could not be read just now") from _failed[
            "error"]


def payload() -> dict[str, Any]:
    """The cached payload, computed on a bounded connection of its own on a miss. Raises when
    the database cannot be asked (callers fall back), and raises FamousUnavailable at once while
    a failure is recent."""
    graph_stamp.graph.check()
    hit = famous_cache.get(_KEY)
    if hit is not None:
        return hit
    _recent_failure()
    with _compute_lock:  # one computation for a burst of cold requests
        hit = famous_cache.get(_KEY)
        if hit is not None:
            return hit
        _recent_failure()  # the computation this request waited on failed
        from api.deps import bounded_db

        cleared = famous_cache.cleared
        try:
            with bounded_db(statement_timeout_ms=10_000) as conn:
                value = compute(conn)
        except Exception as exc:
            _failed["at"], _failed["error"] = time.monotonic(), exc
            raise
        _failed["at"] = _failed["error"] = None
        famous_cache.put(_KEY, value, cleared=cleared)
        return value


# ---- the /planets page -------------------------------------------------------------------------

INTRO = (
    "These are the exoplanets people search for by name. For each one, this page shows what each "
    "archive with claims about it asserts (the NASA Exoplanet Archive's planet tables, NASA's TOI "
    "table, ExoFOP or the Kepler KOI table) and names the attributes on which the sources "
    "disagree. It does not pick a winner; each planet's page shows every value with its source."
)


def _plain(value: float) -> str:
    """The number at the precision it was read with (the shortest text that reads back as it)."""
    text = repr(float(value))
    return text[:-2] if text.endswith(".0") else text


def range_text(lo: float, hi: float) -> tuple[str, str]:
    """Both ends of a range as printed: rounded like the rest of the page, unless rounding would
    print the same number twice, in which case each end at the precision it was read with."""
    a, b = fmt(lo), fmt(hi)
    return (a, b) if a != b else (_plain(lo), _plain(hi))


# the radius sentence by radius_qualifier
_RADIUS_TEXT = {
    None: "Radius {} Earth radii.",
    "calculated": "Radius about {} Earth radii, estimated from the mass.",
    "upper_limit": "Radius less than {} Earth radii.",
    "lower_limit": "Radius more than {} Earth radii.",
}


def _details(p: dict[str, Any]) -> list[str]:
    out = []
    if p["aliases"]:
        out.append(f"Also written {_join(p['aliases'])}.")
    if p["host"]:
        out.append(f"Host star {p['host']}.")
    if p["radius_range"]:
        lo, hi = range_text(*p["radius_range"])
        out.append(f"Radius claims range from {lo} to {hi} Earth radii.")
    elif p["radius_re"] is not None:
        out.append(_RADIUS_TEXT[p["radius_qualifier"]].format(fmt(p["radius_re"])))
    if p["period_days"] is not None:
        out.append(f"Orbital period {fmt(p['period_days'])} days.")
    if p["sources"]:
        out.append(f"Archives with claims: {_join(p['sources'])}.")
    words = [_CONFLICT_WORD.get(a, a) for a in p["conflicts"]]
    # the conflicts are counted per source table (the dossier's rule), so two NASA tables can
    # disagree with no second archive involved: "sources", as the dossier says, not "archives"
    out.append(f"The sources disagree on {_join(words)}." if words
               else "No disagreement between the sources is recorded.")
    return out


def planets_body(data: dict[str, Any], heading: str) -> dict[str, Any]:
    """``{"heading", "blocks"}`` for api/seo.render_body: the intro and one entry per planet."""
    items = [{"href": p["path"], "text": p["name"], "details": _details(p)}
             for p in data["planets"]]
    blocks: list[dict[str, Any]] = [{"type": "p", "text": INTRO}]
    if items:
        blocks.append({"type": "list", "items": items})
    return {"heading": heading, "blocks": blocks}


def planets_jsonld(data: dict[str, Any], origin: str, canonical: str,
                   title: str, description: str) -> dict[str, Any]:
    """A CollectionPage whose ItemList names the planets listed on the page, with their URLs."""
    return {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "@id": f"{canonical}#page",
        "url": canonical,
        "name": title,
        "description": description,
        "isPartOf": {"@id": f"{origin}/#website"},
        "author": {"@id": AUTHOR_ID},
        "mainEntity": {
            "@type": "ItemList",
            "numberOfItems": len(data["planets"]),
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": p["name"],
                 "url": f"{origin}{p['path']}"}
                for i, p in enumerate(data["planets"], start=1)
            ],
        },
    }


def planets_head(data: dict[str, Any], origin: str, title: str,
                 description: str, heading: str) -> dict[str, Any]:
    """The /planets head for api/seo.render_head. Pure: the route's own title and description
    (web/public/seo-routes.json), the JSON-LD list and the prerendered body."""
    canonical = f"{origin}{PATH}"
    return {
        "title": title,
        "description": description,
        "canonical_path": PATH,
        "jsonld": planets_jsonld(data, origin, canonical, title, description),
        "body": planets_body(data, heading),
    }


def lookup_head(origin: str) -> dict[str, Any] | None:
    """The /planets head, or None when the payload cannot be computed (the route table's
    generic head is served instead)."""
    from api.seo import _heading, load_routes, match

    entry = match(PATH)
    if entry is None:
        return None
    try:
        data = payload()
    except Exception:
        log.warning("/planets: the famous list could not be read; serving the generic head",
                    exc_info=True)
        return None
    site = load_routes()["site"]["name"]
    return planets_head(data, origin, entry["title"], entry["description"],
                        _heading(site, entry["title"]))
