"""A conflict list as CSV, for a spreadsheet or a notebook (GET /api/conflicts.csv).

The rows are those of ``api.queries.list_conflicts``, so the file and the page cannot disagree on
what counts. One row per planet (per host for the temperatures), and always the same columns for the
same list, one per source among them, so that two files line up whatever they hold.

CSV has no place for a note, and a comment line would be read as data: the day the graph was built
and whose data it is stand in the file's name, and on the page beside the link.

Pure: text in, text out.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any
from urllib.parse import quote

# In the order of a dossier's table. A source the graph gains later gets its column after these.
SOURCES = ("exofop_toi", "exofop_ctoi", "nea_toi", "koi", "ps", "pscomppars")

CREDIT = "nasa-exoplanet-archive-and-exofop"

# A spreadsheet runs a cell that begins with one of these as a formula, also out of a CSV file.
_FORMULA = re.compile(r"[=+\-@\t\r\n]")
_PLAIN_NUMBER = re.compile(r"[-+]?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?")


def cell(value: Any) -> str:
    """One value as the file writes it. Text that a spreadsheet would run as a formula gets an
    apostrophe in front, the spreadsheet's own sign for text; a number stays a number."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value).removesuffix(".0")
    text = str(value)
    return f"'{text}" if _FORMULA.match(text) and not _PLAIN_NUMBER.fullmatch(text) else text


# The two claims that fit together least and how far apart they are (identity/disagree.py), each
# with the margin that faces the other: the upper one of the lower value, the lower one of the
# higher, or the only one that its source gives. Empty where the claims have no margins.
TENSION = {column: column for column in (
    "sigma", "sigma_low", "sigma_low_margin", "sigma_low_by",
    "sigma_high", "sigma_high_margin", "sigma_high_by")}


def _flat(tension: dict[str, Any] | None) -> dict[str, Any]:
    if not tension:
        return dict.fromkeys(TENSION)
    flat = {"sigma": tension["sigma"]}
    for end, facing, other in (("low", "err_plus", "err_minus"), ("high", "err_minus", "err_plus")):
        claim = tension[end]
        flat |= {f"sigma_{end}": claim["value"], f"sigma_{end}_by": claim["by"],
                 f"sigma_{end}_margin": claim[facing] or claim[other]}
    return flat


def _said(source: dict[str, Any]) -> str:
    """What one source says: its value, or its lowest and highest when it holds several."""
    lo, hi = cell(source["min"]), cell(source["max"])
    return lo if lo == hi else f"{lo} to {hi}"


def render(page: dict[str, Any], attribute: str, origin: str) -> str:
    """The rows of ``page`` (a ``list_conflicts`` answer) as CSV text, with a header line."""
    verdicts = attribute == "disposition"
    said: list[dict[str, str]] = []
    for row in page["rows"]:
        by_source: dict[str, str] = {}
        for s in row["by_source"]:
            word = cell(s["disposition"]) if verdicts else _said(s)
            by_source[s["source"]] = "; ".join(filter(None, (by_source.get(s["source"]), word)))
        said.append(by_source)
    sources = [*SOURCES, *sorted({s for by_source in said for s in by_source} - {*SOURCES})]

    if verdicts:
        columns = {"false_positive_vs_planet": "dramatic"}
    else:
        columns = {f"resolved_{attribute}": "resolved_value",
                   "resolved_qualifier": "resolved_qualifier",  # empty for a plain value
                   f"lowest_{attribute}": "min", f"highest_{attribute}": "max",
                   "spread_percent": "spread_pct", **TENSION}
        if attribute == "period_days":
            columns["whole_multiple"] = "times"

    out = io.StringIO()
    write = csv.writer(out).writerow
    write(["planet", "host", "tic_id", "address", "resolved_disposition", *columns, *sources])
    for row, by_source in zip(page["rows"], said, strict=True):
        row = {**row, **_flat(row.get("tension"))}
        # the row's one lasting address, where the API gives it; its numeric id is reassigned
        # every night and has no place in a file that somebody keeps
        ident = row.get("preferred_id")
        write([
            *(cell(row[k]) for k in ("target", "host", "tic_id")),
            f"{origin}/target/{quote(ident, safe="!*'()")}" if ident else "",
            cell(row["resolved"]),
            *(cell(row[k]) for k in columns.values()),
            *(by_source.get(s, "") for s in sources),
        ])
    return out.getvalue()


def filename(
    ctype: str, day: str, q: str = "", dramatic: bool = False, min_sigma: float = 0
) -> str:
    """What the file is called: the list, the filters on it, the day the graph was built, and whose
    data it is. Letters, digits and hyphens alone, whatever was typed."""
    typed = re.sub(r"[^a-z0-9]+", "-", q.lower()).strip("-")[:40].strip("-")
    parts = ["exodossier", ctype, "conflicts", "false-positive-vs-planet" if dramatic else "",
             f"from-{min_sigma:g}-sigma".replace(".", "-") if min_sigma else "",
             typed, day, CREDIT]
    return "-".join(filter(None, parts)) + ".csv"
