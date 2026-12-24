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
    "CONTROVERSIAL": "controversial",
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
    """"ExoFOP says false positive, the NASA Archive confirmed." (the canonical values that count,
    by source)."""
    parts = []
    for label, items in _by_source(_counting(claims), "disposition").items():
        canon = sorted({i["canonical_disposition"] for i in items if i["canonical_disposition"]})
        if canon:
            parts.append(f"{label}: {' / '.join(_DISPOSITION.get(c, c.lower()) for c in canon)}")
    return f"Disposition by source: {'; '.join(parts)}." if parts else None


def _range(values: list[float]) -> str:
    lo, hi = min(values), max(values)
    return fmt(lo) if fmt(lo) == fmt(hi) else f"{fmt(lo)} to {fmt(hi)}"


# attribute -> (what it is called, its unit) in a sentence
_QUANTITY = {
    "planet_radius_re": ("radius", "Earth radii"),
    "planet_mass_me": ("mass", "Earth masses"),
    "period_days": ("orbital period", "days"),
}
# what source_assertion.qualifier says of a value, before the name or before the number
_KIND_OF = {"calculated": "estimated ", "msini": "minimum "}
_BOUND = {"upper_limit": "less than ", "lower_limit": "more than "}


def said(attribute: str, value: float, qualifier: str | None) -> str:
    """"radius of 1.07 Earth radii", "minimum mass of 146 Earth masses", "estimated radius of 14.1
    Earth radii", "mass of less than 3 Earth masses": the value, and what kind of value it is."""
    name, unit = _QUANTITY[attribute]
    return (f"{_KIND_OF.get(qualifier, '')}{name} of "
            f"{_BOUND.get(qualifier, '')}{fmt(value)} {unit}")


def _counting(claims: list[dict]) -> list[dict]:
    """The claims that no rule of identity/disagree.py sets aside."""
    return [c for c in claims if c.get("set_aside") is None]


def _measured(claims: list[dict]) -> list[dict]:
    """The claims somebody measured: no limits, minimum masses or values filled in from others, no
    default temperature and no table that NASA has replaced."""
    return [c for c in _counting(claims) if c["qualifier"] is None]


def _size(facts: dict[str, Any]) -> str | None:
    """How big the planet is, by the best evidence there is: every source's measured radius (one
    that is set aside only when there is no other, as on the page: many a false positive is a star,
    larger than the Sun); without one its mass; without either, the radius on file, said to be an
    estimate or a limit."""
    plain = [c for c in facts["claims"]
             if c["attribute"] == "planet_radius_re" and c["qualifier"] is None]
    text = _numeric(_counting(plain) or plain, "planet_radius_re", "Earth radii", "Radius")
    if text:
        return text
    for attribute in ("planet_mass_me", "planet_radius_re"):
        value, qualifier = facts.get(attribute), facts["qualifiers"].get(attribute)
        if value is None or (attribute == "planet_mass_me" and qualifier == "calculated"):
            continue
        phrase = said(attribute, value, qualifier)
        return f"{phrase[0].upper()}{phrase[1:]}."
    return None


# The Archive's words for a discovery that no single place made.
_SHARED_DISCOVERY = {"Multiple Observatories": "several observatories",
                     "Multiple Facilities": "several facilities"}


def discovered(facts: dict[str, Any]) -> str | None:
    """"Discovered in 2005 by microlensing, credited to OGLE." from whichever of the three are on
    record. Not "by OGLE": the Archive credits the place whose observations found the planet, which
    for HD 209458 b is an observatory and for TRAPPIST-1 e "Multiple Observatories"."""
    place, year, how = (facts.get(k) for k in ("disc_facility", "disc_year", "discovery_method"))
    if not (place or year or how):
        return None
    credit = f"credited to {_SHARED_DISCOVERY.get(place, place)}" if place else ""
    if not (year or how):
        return f"Discovery {credit}."
    return (f"Discovered{f' in {year}' if year else ''}{f' by {how.lower()}' if how else ''}"
            f"{f', {credit}' if credit else ''}.")


LY_PER_PC = 3.26156


def distance(facts: dict[str, Any]) -> str | None:
    """"Distance 552 parsecs (1,800 light-years)."; the light-years are ours, from the parsecs."""
    pc = facts.get("distance_pc")
    if pc is None:
        return None
    ly = pc * LY_PER_PC
    far = f"{float(f'{ly:.3g}'):,.0f}" if ly >= 100 else fmt(ly)
    return f"Distance {fmt(pc)} parsecs ({far} light-years)."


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


def own_names(facts: dict[str, Any]) -> list[str]:
    """What the planet is called besides its place in a catalog: Dimidium for 51 Peg b."""
    return sorted({i["id_value"] for i in facts["identifiers"]
                   if i["owner"] == "candidate" and i["id_type"] == "proper_name"})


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
    sentences = [f"Also called {_join(names)}." for names in [own_names(facts)] if names]
    words = [_CONFLICT_WORD[a] for a in _CONFLICT_WORD if a in facts["conflict_attributes"]]
    if words:
        sentences.append(f"Sources disagree on {_join(words)}.")
    sentences += [s for s in (_dispositions(claims), _size(facts)) if s]
    host = facts.get("host")
    if host:
        tic_id = facts.get("tic_id")
        tic = f" (TIC {tic_id})" if tic_id and host != f"TIC {tic_id}" else ""
        sentences.append(f"Host star {host}{tic}.")
    teff = _numeric(_measured(claims), "teff_k", "K", "Host Teff")
    if teff and "teff_k" in facts["conflict_attributes"]:
        sentences.append(teff)
    elif facts.get("teff_k") is not None:
        bound = _BOUND.get(facts["qualifiers"].get("teff_k"), "")
        sentences.append(f"Host Teff {bound}{fmt(facts['teff_k'])} K.")
    if facts.get("period_days") is not None:
        bound = _BOUND.get(facts["qualifiers"].get("period_days"), "")
        sentences.append(f"Orbital period {bound}{fmt(facts['period_days'])} days.")
    sentences += [s for s in (discovered(facts), distance(facts)) if s]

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
            i["id_value"] if i["id_type"] in ("name", "proper_name")
            else f"{i['id_type'].upper()} {i['id_value']}"
            for i in facts["identifiers"]
            if i["owner"] == "candidate"
            and i["id_type"] in ("toi", "koi", "ctoi", "name", "proper_name")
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
    "planet_mass_me": "Planet mass (Earth masses)",
    "period_days": "Orbital period (days)",
    "semi_major_axis_au": "Orbit size (au)",
    "depth_ppm": "Transit depth (ppm)",
    "teff_k": "Host Teff (K)",
    "mstar_msun": "Host mass (solar masses)",
    "distance_pc": "Distance (parsecs)",
}

# A planet found one of these ways was seen beside its star, or bent light there: the Archive's
# column for the size of an orbit then holds how far apart the two are on the sky (its definition of
# pl_orbsmax). The page says the same (web/src/lib/attributes.ts).
_SEEN_BESIDE_THE_STAR = ("Microlensing", "Imaging")

# the kinds of value a cell can hold, in the order it lists them: qualifier -> its words around
# one value, and around several
_CELL_KIND: dict[str | None, tuple[str, str]] = {
    None: ("{}", "{}"),
    "msini": ("minimum mass {}", "minimum mass {}"),
    "calculated": ("{}, estimated from the {basis}", "{}, estimated from the {basis}"),
    "lower_limit": ("lower limit {}", "lower limits {}"),
    "upper_limit": ("upper limit {}", "upper limits {}"),
}
# what the Archive's composite table estimates a value from when nobody has measured it
_BASIS = {"planet_radius_re": "mass", "planet_mass_me": "radius"}
# why a claim does not count (identity/disagree.py), in the page's words (web/src/lib/claims.ts)
_SET_ASIDE = {
    "tess_default": "TESS default, not measured",
    "superseded_table": "from a replaced Kepler table",
    "larger_than_sun": "larger than the Sun",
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
    (("candidate", "proper_name"), "Also called"),
    (("star", "name"), "Host names"),
    (("star", "proper_name"), "Host also called"),
)

PLANETS_LINK = {"href": "/planets", "text": "Famous exoplanets: what each archive says"}
NOT_IN_PLANET_TABLES = (
    "Only the Kepler KOI table calls this a confirmed planet. NASA's planet tables, where it "
    "lists the planets it accepts today, do not include it."
)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _disposition_cell(items: list[dict]) -> str:
    """Each verdict as the source writes it, with the canonical reading when it says more. A label
    that NASA gives to one set of values is no verdict on the planet, and is only counted."""
    counted = _counting(items)
    parts = []
    for raw in sorted({i["value"] for i in counted or items}):
        canon = {i["canonical_disposition"] for i in items
                 if i["value"] == raw and i["canonical_disposition"]}
        words = sorted(_DISPOSITION.get(c, c.lower()) for c in canon)
        if words and " / ".join(words).lower() != raw.lower():
            parts.append(f"{raw} ({' / '.join(words)})")
        else:
            parts.append(raw)
    text = " / ".join(parts)
    labels = len({i["value"] for i in items if i.get("set_aside")})
    return f"{text}, {_plural(labels, 'label')} set aside" if counted and labels else text


def _spread(items: list[dict]) -> tuple[str, int]:
    """The value as the source writes it, several as their range (the source's own text for the
    lowest and the highest), and how many different values there are."""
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
    # distinct numbers, not distinct texts: "1.5" and "1.50" are one value
    return text, len({v for v, _r in numeric}) + len(other)


def _numeric_cell(items: list[dict], references: int | None, basis: str | None) -> str:
    """Measured values first, then minimum masses, estimates (from ``basis``) and limits, each named
    as what it is, with how many references (ps) or values stand behind the cell. A value that does
    not count is no end of the range: it is counted beside it, or shown with the reason when it is
    all there is."""
    counted = _counting(items)
    parts, count = [], 0
    for qualifier, words in _CELL_KIND.items():
        group = [i for i in counted or items if i["qualifier"] == qualifier]
        if group:
            text, n = _spread(group)
            count += n
            parts.append(words[n > 1].format(text, basis=basis))
    notes = []
    if references and references > 1:
        notes.append(_plural(references, "reference"))
    elif count > 1:
        notes.append(_plural(count, "value"))
    aside = [i for i in items if i.get("set_aside")]
    if aside and counted:
        notes.append(f"{_plural(_spread(aside)[1], 'value')} set aside")
    elif aside:
        notes.append(_SET_ASIDE.get(aside[0]["set_aside"], "set aside"))
    return "; ".join(parts) + (f" ({', '.join(notes)})" if notes else "")


def archive_table(facts: dict[str, Any]) -> dict[str, Any] | None:
    """``{"caption", "columns", "rows"}``: one row per attribute any source speaks to, one column
    per source that speaks to any of them; None when no source does."""
    claims = [c for c in facts["claims"] if c["attribute"] in _ROW and c["source"] in _COLUMN]
    if not claims:
        return None
    sources = [s for s in _COLUMN if any(c["source"] == s for c in claims)]
    refs = facts.get("ps_references") or {}
    # an estimate comes from the planet's other number, and that mass is often only a minimum
    basis = _BASIS | ({"planet_radius_re": "minimum mass"}
                      if facts["qualifiers"].get("planet_mass_me") == "msini" else {})
    rows = []
    for attr, label in _ROW.items():
        if attr == "semi_major_axis_au" and facts.get("discovery_method") in _SEEN_BESIDE_THE_STAR:
            label = "Separation from its star (au)"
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
                cells.append(_numeric_cell(items, refs.get(attr) if s == "ps" else None,
                                           basis.get(attr)))
        rows.append({"label": label, "cells": cells})
    return {"caption": "What each archive says", "columns": [_COLUMN[s] for s in sources],
            "rows": rows}


def _source_of(facts: dict[str, Any], attribute: str, value: Any) -> str | None:
    """The first source, in column order, whose claim is the value the graph keeps for the
    planet (and the same kind of value): the citation for it in the summary sentence."""
    for s in _COLUMN:
        for c in facts["claims"]:
            if c["attribute"] != attribute or c["source"] != s:
                continue
            if attribute == "disposition":
                if c["canonical_disposition"] == value:
                    return _CITE[s]
            elif (_num(c["value"]) == value
                  and c["qualifier"] == facts["qualifiers"].get(attribute)):
                return _CITE[s]
    return None


def summary_for(facts: dict[str, Any]) -> str | None:
    """One sentence: the disposition, host, radius, mass and period the dossier shows, each with
    the source that asserts that value (once, at the end, when one source asserts them all). A
    mass the Archive only estimated from the radius is left to the table."""
    parts: list[tuple[str, str | None]] = []  # (text, its source; None for the host)
    if facts.get("disposition"):
        word = _DISPOSITION.get(facts["disposition"], facts["disposition"].lower())
        parts.append((f"is listed as {word}",
                      _source_of(facts, "disposition", facts["disposition"])))
    at = None
    if facts.get("host"):
        # nothing orbits the star of a false positive
        verb = "was seen at" if facts.get("disposition") == "FALSE_POSITIVE" else "orbits"
        at = f"{verb} {facts['host']}"
        parts.append((at, None))  # the host needs no citation
    for attribute in _QUANTITY:
        value, qualifier = facts.get(attribute), facts["qualifiers"].get(attribute)
        if value is None or (attribute == "planet_mass_me" and qualifier == "calculated"):
            continue
        phrase = said(attribute, value, qualifier)
        parts.append((f"has {'an' if phrase[0] in 'aeio' else 'a'} {phrase}",
                      _source_of(facts, attribute, value)))
    if not parts:
        return None
    names = own_names(facts)
    who = facts["name"] + (f", also called {_join(names)}," if names else "")
    # every value the same source's: cite it once; otherwise each value its own source, and a
    # value no claim carries (the graph's own row) is stated without one
    cited = {src for text, src in parts if text != at}
    if len(cited) == 1 and None not in cited:
        return f"{who} {_join([t for t, _s in parts])}, according to {cited.pop()}."
    texts = [f"{t} ({src})" if src else t for t, src in parts]
    return f"{who} {_join(texts)}."


def only_source(facts: dict[str, Any]) -> str | None:
    """The one source that has the planet, which has nobody to disagree with; None for several."""
    sources = {c["source"] for c in facts["claims"]}
    if len(sources) != 1:
        return None
    source = sources.pop()
    return _CITE.get(source, source)


def conflict_line(facts: dict[str, Any]) -> str:
    words = [_CONFLICT_WORD[a] for a in _CONFLICT_WORD if a in facts["conflict_attributes"]]
    if words:
        return f"The sources disagree on {_join(words)}."
    only = only_source(facts)
    return (f"One source only: {only}." if only
            else "No disagreement between these sources is recorded.")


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
    if facts.get("not_in_planet_tables"):
        blocks.append({"type": "p", "text": NOT_IN_PLANET_TABLES})
    found = " ".join(s for s in (discovered(facts), distance(facts)) if s)
    if found:
        blocks.append({"type": "p", "text": found})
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
    """The head for one planet: ``{"title", "description", "canonical_path", "jsonld", "body",
    "image"}`` (``body``: the prerendered dossier, ``dossier_body``; ``image``: its share card,
    api/share_card.py, as a site-relative ``path`` and the ``alt`` that says what it shows).

    The canonical is the planet's preferred address; a planet with none that survives the
    rebuild (``preferred_id`` None) canonicalises to the address it was asked for, ``ident``."""
    preferred = facts["preferred_id"]
    if preferred is None:
        preferred = ident.strip() if ident is not None else str(facts["eid"])
    path = target_path(preferred)
    title = title_for(facts)
    description = description_for(facts)
    from api import share_card  # which reads this module's vocabulary

    card = share_card.card_for(facts)
    return {
        "title": title,
        "description": description,
        "canonical_path": path,
        "jsonld": jsonld_for(facts, f"{origin}{path}", origin, title, description),
        "body": dossier_body(facts),
        "image": {"path": f"/og{path}.png?v={share_card.version(card)}",
                  "alt": share_card.alt(card)},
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
        self.cleared = 0  # how many times clear() was called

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

    def put(self, key: str, value: dict[str, Any], ttl_s: float | None = None,
            cleared: int | None = None) -> None:
        """Keep ``value``. ``cleared`` is the count from before it was read: when the cache has
        been cleared since, the value is dropped, because a rebuild does not wait for its readers
        and this one may be of the graph before it."""
        with self._lock:
            if cleared is not None and cleared != self.cleared:
                return
            self._items[key] = (time.monotonic() + (self.ttl_s if ttl_s is None else ttl_s),
                                value)
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self.cleared += 1


head_cache = HeadCache()
graph_stamp.graph.on_change(head_cache.clear)


def _key(ident: str) -> str:
    # the resolver is case-insensitive and strips; a numeric id is the same either way
    return ident.strip().lower()


def _head(facts: dict[str, Any], ident: str, origin: str) -> dict[str, Any]:
    return MISSING if facts is MISSING else compose(facts, origin, ident)


def lookup(ident: str, origin: str) -> dict[str, Any] | None:
    """The composed head for ``ident``, ``MISSING`` when nothing resolves, or None when the
    database could not be asked in time (the caller then serves the route table's generic
    head)."""
    facts = facts_for(ident)
    return None if facts is None else _head(facts, ident, origin)


def facts_for(ident: str) -> dict[str, Any] | None:
    """What ``ident``'s head and share card are made of, cached; ``MISSING`` or None as above.

    The connection is bounded (api.deps.bounded_db): an unreachable host, the rebuild's lock or
    a slow statement makes this give up within seconds instead of holding a worker thread."""
    key = _key(ident)
    check_stamp = graph_stamp.graph.claim()
    if not check_stamp:
        cached = head_cache.get(key)
        if cached is not None:
            return cached
    from api.deps import bounded_db
    from api.queries import graph_stamp as read_stamp
    from api.queries import target_head_facts

    try:
        with bounded_db() as conn:
            if check_stamp:
                graph_stamp.graph.observe(read_stamp(conn))
            cleared = head_cache.cleared
            facts = head_cache.get(key)
            if facts is None:
                facts = target_head_facts(conn, ident)
                facts = MISSING if facts is None else facts
                head_cache.put(key, facts, MISSING_TTL_S if facts is MISSING else None, cleared)
    except Exception:
        # a page must never fail for want of its head: the generic one is still correct, and a
        # head cached before the failure is still the best guess
        log.warning("target head for %r failed; serving the cached or generic head", ident,
                    exc_info=True)
        return head_cache.get(key)
    return facts
