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
    return fmt(lo) if fmt(lo) == fmt(hi) else f"{fmt(lo)} to {fmt(hi)}"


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


# ---- the prerendered body --------------------------------------------------------------------
# What a crawler that runs no script reads inside the page's .prerender block (api/seo.py renders
# it; React clears it). Structured blocks, not HTML: every string here is entity text that seo.py
# escapes. Each value is one a source row asserts, or the graph's own row for the planet.

# source -> its column in "What each archive says", in column order (NASA, ExoFOP, KOI)
_COLUMN = {
    "pscomppars": "NASA Archive, composite table",
    "ps": "NASA Archive, per publication",
    "nea_toi": "NASA TOI table",
    "exofop_toi": "ExoFOP TOI",
    "exofop_ctoi": "ExoFOP CTOI",
    "koi": "Kepler KOI table",
}

# source -> how the summary sentence cites it
_CITE = {
    "pscomppars": "the NASA Archive's composite table",
    "ps": "the NASA Archive's per-publication table",
    "nea_toi": "NASA's TOI table",
    "exofop_toi": "ExoFOP's TOI table",
    "exofop_ctoi": "ExoFOP's CTOI table",
    "koi": "the Kepler KOI table",
}

# attribute -> its row label; the order is the table's
_ROW = {
    "disposition": "Disposition",
    "planet_radius_re": "Planet radius (Earth radii)",
    "period_days": "Orbital period (days)",
    "depth_ppm": "Transit depth (ppm)",
    "teff_k": "Host Teff (K)",
}

# crosswalk: (owner, id_type) -> label, in the order listed
_CROSSWALK = (
    (("candidate", "toi"), "TOI"),
    (("candidate", "koi"), "KOI"),
    (("candidate", "ctoi"), "CTOI"),
    (("star", "tic"), "TIC"),
    (("star", "kic"), "KIC"),
    (("star", "epic"), "EPIC"),
    (("star", "gaia_dr3"), "Gaia DR3"),
    (("star", "hd"), "HD"),
    (("star", "hip"), "HIP"),
    (("candidate", "name"), "Planet names"),
    (("star", "name"), "Host names"),
)

PLANETS_LINK = {"href": "/planets", "text": "Famous exoplanets: what each archive says"}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _disposition_cell(items: list[dict]) -> str:
    """Each value as the source writes it, with the canonical reading when it says more."""
    parts = []
    for raw in sorted({i["value"] for i in items}):
        canon = {i["canonical_disposition"] for i in items
                 if i["value"] == raw and i["canonical_disposition"]}
        words = sorted(_DISPOSITION.get(c, c.lower()) for c in canon)
        if words and " / ".join(words).lower() != raw.lower():
            parts.append(f"{raw} ({' / '.join(words)})")
        else:
            parts.append(raw)
    return " / ".join(parts)


def _numeric_cell(items: list[dict], publications: int | None) -> str:
    """The value as the source writes it; several values as their range (the source's own text
    for the lowest and the highest), with how many publications (ps) or values stand behind it."""
    raw = sorted({i["value"] for i in items})
    numeric = sorted(((v, r) for r in raw if (v := _num(r)) is not None), key=lambda t: t[0])
    other = [r for r in raw if _num(r) is None]
    if not numeric:
        text = " / ".join(other)
    elif numeric[0][0] == numeric[-1][0]:
        text = numeric[0][1]
    else:
        text = f"{numeric[0][1]} to {numeric[-1][1]}"
    if other and numeric:
        text = " / ".join([text, *other])
    if publications and publications > 1:
        text += f" ({_plural(publications, 'publication')})"
    else:
        # distinct numbers, not distinct texts: "1.5" and "1.50" are one value
        count = len({v for v, _r in numeric}) + len(other)
        if count > 1:
            text += f" ({_plural(count, 'value')})"
    return text


def archive_table(facts: dict[str, Any]) -> dict[str, Any] | None:
    """``{"caption", "columns", "rows"}``: one row per attribute any source speaks to, one column
    per source that speaks to any of them; None when no source does."""
    claims = [c for c in facts["claims"] if c["attribute"] in _ROW and c["source"] in _COLUMN]
    if not claims:
        return None
    sources = [s for s in _COLUMN if any(c["source"] == s for c in claims)]
    pubs = facts.get("ps_publications") or {}
    rows = []
    for attr, label in _ROW.items():
        per_source = {s: [c for c in claims if c["attribute"] == attr and c["source"] == s]
                      for s in sources}
        if not any(per_source.values()):
            continue
        cells = []
        for s in sources:
            items = per_source[s]
            if not items:
                cells.append("")
            elif attr == "disposition":
                cells.append(_disposition_cell(items))
            else:
                cells.append(_numeric_cell(items, pubs.get(attr) if s == "ps" else None))
        rows.append({"label": label, "cells": cells})
    return {"caption": "What each archive says", "columns": [_COLUMN[s] for s in sources],
            "rows": rows}


def _source_of(facts: dict[str, Any], attribute: str, value: Any) -> str | None:
    """The first source, in column order, whose claim is the value the graph keeps for the
    planet: the citation for that value in the summary sentence."""
    for s in _COLUMN:
        for c in facts["claims"]:
            if c["attribute"] != attribute or c["source"] != s:
                continue
            if attribute == "disposition":
                if c["canonical_disposition"] == value:
                    return _CITE[s]
            elif (v := _num(c["value"])) is not None and v == value:
                return _CITE[s]
    return None


def summary_for(facts: dict[str, Any]) -> str | None:
    """One sentence: the disposition, host, radius and period the dossier shows, each with the
    source that asserts that value (once, at the end, when one source asserts them all)."""
    parts: list[tuple[str, str | None]] = []  # (text, its source; None for the host)
    if facts.get("disposition"):
        word = _DISPOSITION.get(facts["disposition"], facts["disposition"].lower())
        parts.append((f"is listed as {word}",
                      _source_of(facts, "disposition", facts["disposition"])))
    if facts.get("host"):
        parts.append((f"orbits {facts['host']}", None))  # the host needs no citation
    if facts.get("planet_radius_re") is not None:
        parts.append((f"has a radius of {fmt(facts['planet_radius_re'])} Earth radii",
                      _source_of(facts, "planet_radius_re", facts["planet_radius_re"])))
    if facts.get("period_days") is not None:
        parts.append((f"has an orbital period of {fmt(facts['period_days'])} days",
                      _source_of(facts, "period_days", facts["period_days"])))
    if not parts:
        return None
    # every value the same source's: cite it once; otherwise each value its own source, and a
    # value no claim carries (the graph's own row) is stated without one
    cited = {src for text, src in parts if not text.startswith("orbits ")}
    if len(cited) == 1 and None not in cited:
        return f"{facts['name']} {_join([t for t, _s in parts])}, according to {cited.pop()}."
    texts = [f"{t} ({src})" if src else t for t, src in parts]
    return f"{facts['name']} {_join(texts)}."


def conflict_line(facts: dict[str, Any]) -> str:
    words = [_CONFLICT_WORD[a] for a in _CONFLICT_WORD if a in facts["conflict_attributes"]]
    if words:
        return f"The sources disagree on {_join(words)}."
    return "No disagreement between these sources is recorded for this planet."


def crosswalk(facts: dict[str, Any]) -> list[dict[str, str]]:
    """``[{"text": "TOI: 700.01"}, ...]``: every identifier the graph links to the planet or its
    host, grouped by kind."""
    out = []
    for (owner, id_type), label in _CROSSWALK:
        values = sorted({i["id_value"] for i in facts["identifiers"]
                         if i["owner"] == owner and i["id_type"] == id_type})
        if values:
            out.append({"text": f"{label}: {', '.join(values)}"})
    return out


def dossier_body(facts: dict[str, Any]) -> dict[str, Any]:
    """``{"heading", "blocks"}`` for api/seo.py: the summary, the per-archive table, the
    disagreement line, the crosswalk and the link to the famous planets."""
    blocks: list[dict[str, Any]] = []
    summary = summary_for(facts)
    if summary:
        blocks.append({"type": "p", "text": summary})
    table = archive_table(facts)
    if table:
        blocks.append({"type": "table", **table})
    blocks.append({"type": "p", "text": conflict_line(facts)})
    ids = crosswalk(facts)
    if ids:
        blocks.append({"type": "list", "title": "Identifiers", "items": ids})
    blocks.append({"type": "list", "items": [PLANETS_LINK]})
    return {"heading": facts["name"], "blocks": blocks}


def compose(facts: dict[str, Any], origin: str, ident: str | None = None) -> dict[str, Any]:
    """The head for one planet: ``{"title", "description", "canonical_path", "jsonld", "body"}``
    (``body``: the prerendered dossier, ``dossier_body``).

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
        "body": dossier_body(facts),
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
