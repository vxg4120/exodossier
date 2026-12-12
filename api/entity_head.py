"""The head a /target/{id} page is served with: its own title, description, canonical and JSON-LD.

The route table gives every target the same "Target · ExoDossier" title and one generic line, and
each identifier variant (TOI, KOI, TIC, planet name, numeric id) canonicalised to itself, so a
crawler saw thousands of near-identical pages competing with each other. ``compose`` turns the
facts ``api.queries.target_head_facts`` reads into a head that names the planet, says what each
source claims about it and where they disagree, and canonicalises every variant to the planet's
one preferred address (``api.queries.preferred_target_id``), one that still names the same
planet after the nightly rebuild. ``lookup`` caches the facts per identifier. api/seo.py writes
the head into the shell; nothing here formats HTML.

``compose`` is pure; ``lookup`` opens its own bounded connection on a cache miss.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import quote

from api import graph_stamp

log = logging.getLogger("api.entity_head")

AUTHOR_ID = "https://vibcreates.com/#vib"

# source -> how a reader knows it. The title names the three archives; the description keeps
# NASA's TOI table apart from its planet tables, since the two often disagree.
_FAMILY = {
    "exofop_toi": "ExoFOP",
    "exofop_ctoi": "ExoFOP",
    "nea_toi": "NASA",
    "ps": "NASA",
    "pscomppars": "NASA",
    "koi": "KOI",
}
_SOURCE = {
    "exofop_toi": "ExoFOP",
    "exofop_ctoi": "ExoFOP",
    "nea_toi": "NASA's TOI table",
    "ps": "the NASA Archive",
    "pscomppars": "the NASA Archive",
    "koi": "the Kepler KOI table",
}
_FAMILY_ORDER = ("NASA", "ExoFOP", "KOI")

_DISPOSITION = {
    "CONFIRMED": "confirmed",
    "KNOWN_PLANET": "known planet",
    "CANDIDATE": "candidate",
    "AMBIGUOUS": "ambiguous",
    "FALSE_POSITIVE": "false positive",
}

# attribute -> its name in "Sources disagree on ..."; the order is the order they are listed in
_CONFLICT_WORD = {
    "disposition": "disposition",
    "planet_radius_re": "radius",
    "teff_k": "Teff",
    "period_days": "period",
    "depth_ppm": "transit depth",
    "duration_hr": "transit duration",
    "rstar_rsun": "stellar radius",
    "logg": "log g",
    "parallax_mas": "parallax",
    "tmag": "TESS magnitude",
    "vmag": "V magnitude",
}

DESCRIPTION_MAX = 300


def target_path(preferred_id: str) -> str:
    """``/target/{id}`` with the id percent-encoded as the client's encodeURIComponent does."""
    return "/target/" + quote(preferred_id, safe="!*'()")


def _num(value: Any) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def fmt(value: float) -> str:
    """Three significant figures without scientific notation: 3480, 37.4, 1.07, 0.546."""
    a = abs(value)
    if a >= 100:
        return f"{value:.0f}"
    if a >= 10:
        text = f"{value:.1f}"
    elif a >= 1:
        text = f"{value:.2f}"
    else:
        text = f"{value:.3g}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _join(words: list[str]) -> str:
    if len(words) <= 1:
        return "".join(words)
    if len(words) == 2:
        return f"{words[0]} and {words[1]}"
    return f"{', '.join(words[:-1])} and {words[-1]}"


def _by_source(claims: list[dict], attribute: str) -> dict[str, list[dict]]:
    """attribute's claims grouped by the source label a reader sees, in a stable order."""
    out: dict[str, list[dict]] = {}
    for c in claims:
        if c["attribute"] == attribute:
            out.setdefault(_SOURCE.get(c["source"], c["source"]), []).append(c)
    return out


def _dispositions(claims: list[dict]) -> str | None:
    """"ExoFOP says false positive, the NASA Archive confirmed." (canonical values, by source)."""
    parts = []
    for label, items in _by_source(claims, "disposition").items():
        canon = sorted({i["canonical_disposition"] for i in items if i["canonical_disposition"]})
        if canon:
            parts.append(f"{label}: {' / '.join(_DISPOSITION.get(c, c.lower()) for c in canon)}")
    return f"Disposition by source: {'; '.join(parts)}." if parts else None


def _range(values: list[float]) -> str:
    lo, hi = min(values), max(values)
    return fmt(lo) if fmt(lo) == fmt(hi) else f"{fmt(lo)}–{fmt(hi)}"


def _numeric(claims: list[dict], attribute: str, unit: str, lead: str) -> str | None:
    """"Radius: 1.07 Earth radii (the NASA Archive), 1.19 (ExoFOP)." Each source's value or
    range."""
    parts = []
    for label, items in _by_source(claims, attribute).items():
        values = [v for v in (_num(i["value"]) for i in items) if v is not None]
        if values:
            parts.append((label, _range(values)))
    if not parts:
        return None
    first, *rest = parts
    text = f"{first[1]} {unit} ({first[0]})"
    text += "".join(f", {v} ({label})" for label, v in rest)
    return f"{lead}: {text}."


def _families(claims: list[dict]) -> list[str]:
    seen = {_FAMILY[c["source"]] for c in claims if c["source"] in _FAMILY}
    return [f for f in _FAMILY_ORDER if f in seen]


def title_for(facts: dict[str, Any]) -> str:
    families = _families(facts["claims"])
    name = facts["name"]
    if len(families) >= 2:
        return f"{name}: what {_join(families)} each say · ExoDossier"
    if families:
        return f"{name}: what {families[0]} says · ExoDossier"
    return f"{name} · ExoDossier"


def description_for(facts: dict[str, Any]) -> str:
    """The real fields, most telling first, cut at a sentence so it reads whole in a result."""
    claims = facts["claims"]
    sentences: list[str] = []
    words = [_CONFLICT_WORD[a] for a in _CONFLICT_WORD if a in facts["conflict_attributes"]]
    if words:
        sentences.append(f"Sources disagree on {_join(words)}.")
    for s in (
        _dispositions(claims),
        _numeric(claims, "planet_radius_re", "Earth radii", "Radius"),
    ):
        if s:
            sentences.append(s)
    host = facts.get("host")
    if host:
        tic_id = facts.get("tic_id")
        tic = f" (TIC {tic_id})" if tic_id and host != f"TIC {tic_id}" else ""
        sentences.append(f"Host star {host}{tic}.")
    teff = _numeric(claims, "teff_k", "K", "Host Teff")
    if teff and "teff_k" in facts["conflict_attributes"]:
        sentences.append(teff)
    elif facts.get("teff_k") is not None:
        sentences.append(f"Host Teff {fmt(facts['teff_k'])} K.")
    if facts.get("period_days") is not None:
        sentences.append(f"Orbital period {fmt(facts['period_days'])} days.")
    if facts.get("disc_facility"):
        sentences.append(f"Discovered by {facts['disc_facility']}.")

    out = ""
    for s in sentences:
        candidate = f"{out} {s}".strip()
        if len(candidate) > DESCRIPTION_MAX and out:
            break
        out = candidate
    if len(out) > DESCRIPTION_MAX:  # one sentence alone too long: cut at a word
        out = out[: DESCRIPTION_MAX - 1].rsplit(" ", 1)[0] + "…"
    return out or f"What every source asserts about {facts['name']}, and where they disagree."


def jsonld_for(facts: dict[str, Any], canonical: str, origin: str, title: str,
               description: str) -> dict[str, Any]:
    """A WebPage about the planet, inside the site's WebSite graph (index.html's @ids)."""
    names = {facts["name"]}
    alternate = sorted(
        {
            i["id_value"] if i["id_type"] == "name" else f"{i['id_type'].upper()} {i['id_value']}"
            for i in facts["identifiers"]
            if i["owner"] == "candidate" and i["id_type"] in ("toi", "koi", "ctoi", "name")
        }
        - names
    )
    about: dict[str, Any] = {"@type": "Thing", "name": facts["name"]}
    if alternate:
        about["alternateName"] = alternate
    if facts.get("host"):
        about["isPartOf"] = {"@type": "Thing", "name": facts["host"]}
        if facts.get("tic_id"):
            about["isPartOf"]["identifier"] = f"TIC {facts['tic_id']}"
    return {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "@id": f"{canonical}#page",
        "url": canonical,
        "name": title,
        "description": description,
        "isPartOf": {"@id": f"{origin}/#website"},
        "author": {"@id": AUTHOR_ID},
        "about": about,
        "breadcrumb": {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "ExoDossier", "item": f"{origin}/"},
                {"@type": "ListItem", "position": 2, "name": facts["name"], "item": canonical},
            ],
        },
    }


def compose(facts: dict[str, Any], origin: str, ident: str | None = None) -> dict[str, Any]:
    """The head for one planet: ``{"title", "description", "canonical_path", "jsonld"}``.

    The canonical is the planet's preferred address; a planet with none that survives the
    rebuild (``preferred_id`` None) canonicalises to the address it was asked for, ``ident``."""
    preferred = facts["preferred_id"]
    if preferred is None:
        preferred = ident.strip() if ident is not None else str(facts["eid"])
    path = target_path(preferred)
    title = title_for(facts)
    description = description_for(facts)
    return {
        "title": title,
        "description": description,
        "canonical_path": path,
        "jsonld": jsonld_for(facts, f"{origin}{path}", origin, title, description),
    }


# ---- the per-identifier cache ----------------------------------------------------------------
# A head changes only with the nightly rebuild, and crawlers ask for the same pages again and
# again. Bounded LRU with a TTL, so an unknown id a scraper invents cannot grow it without limit;
# "nothing resolves" is cached too, for less long (a TOI new in tonight's rebuild should not 404
# for an hour), so a burst of 404s costs one lookup each. What is cached is the facts, not the
# head: compose is cheap and needs the identifier the page was asked for. A graph rebuild
# (api/graph_stamp.py) empties it, since a numeric id may then name another planet.

MISSING: dict[str, Any] = {"missing": True}
MISSING_TTL_S = 300.0


class HeadCache:
    def __init__(self, ttl_s: float = 3600.0, max_entries: int = 4096):
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        # key -> (expiry on the monotonic clock, value)
        self._items: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            hit = self._items.get(key)
            if hit is None:
                return None
            if time.monotonic() >= hit[0]:
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return hit[1]

    def put(self, key: str, value: dict[str, Any], ttl_s: float | None = None) -> None:
        with self._lock:
            self._items[key] = (time.monotonic() + (self.ttl_s if ttl_s is None else ttl_s),
                                value)
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


head_cache = HeadCache()
graph_stamp.graph.on_change(head_cache.clear)


def _key(ident: str) -> str:
    # the resolver is case-insensitive and strips; a numeric id is the same either way
    return ident.strip().lower()


def _head(facts: dict[str, Any], ident: str, origin: str) -> dict[str, Any]:
    return MISSING if facts is MISSING else compose(facts, origin, ident)


def lookup(ident: str, origin: str) -> dict[str, Any] | None:
    """The composed head for ``ident``, ``MISSING`` when nothing resolves, or None when the
    database could not be asked in time (the caller then serves the route table's generic head).

    The connection is bounded (api.deps.bounded_db): an unreachable host, the rebuild's lock or
    a slow statement makes this give up within seconds instead of holding a worker thread."""
    key = _key(ident)
    check_stamp = graph_stamp.graph.claim()
    if not check_stamp:
        cached = head_cache.get(key)
        if cached is not None:
            return _head(cached, ident, origin)
    from api.deps import bounded_db
    from api.queries import graph_stamp as read_stamp
    from api.queries import target_head_facts

    try:
        with bounded_db() as conn:
            if check_stamp:
                graph_stamp.graph.observe(read_stamp(conn))
            facts = head_cache.get(key)
            if facts is None:
                facts = target_head_facts(conn, ident)
                facts = MISSING if facts is None else facts
                head_cache.put(key, facts, MISSING_TTL_S if facts is MISSING else None)
    except Exception:
        # a page must never fail for want of its head: the generic one is still correct, and a
        # head cached before the failure is still the best guess
        log.warning("target head for %r failed; serving the cached or generic head", ident,
                    exc_info=True)
        facts = head_cache.get(key)
        if facts is None:
            return None
    return _head(facts, ident, origin)
