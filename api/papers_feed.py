"""What new papers changed, as an Atom feed: for whoever wants to hear of it without coming by.

One entry per day on which NASA's archive released papers with news in them (api/papers.py), the
newest first, for as long as the page has them. That is about one a week, with everything in it. An
entry goes by its day: its id stays the same when the site is rebuilt and when it moves to another
address (scripts/set_origin.py), so that no reader gets it twice. ``updated`` moves on when NASA
gives a paper in it a new date, as it does when it corrects a number.

The day is that of the page. A paper that is corrected in the month it came out in has its first day
only for as long as a copy of the archive's table has it (scripts/prune_snapshots.py), some days.
Then it goes by the day of the correction, there and here, and a reader has it a second time.

The numbers have the digits and the margins that the page gives them (web/src/lib/format.ts and
web/src/lib/margins.ts), and the feed has the page's own title and description.

Pure: the answer of ``api.papers.latest_papers`` in, XML out.
"""

from __future__ import annotations

import datetime as dt
import re
from calendar import month_name
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from typing import Any
from xml.etree import ElementTree as ET

from api.entity_head import _KIND_OF, _QUANTITY, _join, target_path
from api.papers import KINDS
from api.seo import match

PATH = "/papers.xml"
# A tag URI (RFC 4151) names a thing by a domain and a day on which it was its author's. It is no
# address, and stays what it is when the site moves away from that domain.
_ID = "tag:vibcreates.com,2026-12-23:exodossier/papers"

# as the page says it (web/src/views/Papers.tsx)
_ONLY_HERE = ("<p>Some may be new only to the archive: a paper can repeat what another one "
              "measured.</p>\n")
_ONE_OF = {"changed": "changed number", "first": "first number", "new": "new planet"}


# ---- numbers -------------------------------------------------------------------------------------


def _rounded(value: Decimal, place: int) -> str:
    """``value`` to the digit that stands for ten to the ``place``, without the zeros behind it."""
    text = f"{value.quantize(Decimal(1).scaleb(place), ROUND_HALF_UP):,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _last_place(value: Decimal) -> int:
    """Where a number ends: after four digits, or one behind the point from 100,000 on."""
    return -1 if abs(value) >= 100_000 else value.adjusted() - 3


def number(value: float) -> str:
    exact = Decimal(value)
    if not 0.001 <= abs(value) < 1e9:
        return f"{exact:.2e}"
    return _rounded(exact, _last_place(exact))


def margin(value: float, up: float | None, down: float | None) -> str:
    """" ± 0.11", or " +0.12 −0.09" where the two sides differ. Nothing where nobody says, nor where
    it is less than what the digits of the number leave out."""
    if max(up or 0, down or 0) < Decimal(1).scaleb(_last_place(Decimal(value))) / 2:
        return ""
    plus, minus = (_rounded(Decimal(side), Decimal(side).adjusted() - 1) if side else ""
                   for side in (up, down))
    if plus == minus:
        return f" ± {plus}"
    return f"{plus and f' +{plus}'}{minus and f' −{minus}'}"


# ---- the lines of an entry -----------------------------------------------------------------------


def _said(of: dict[str, Any], unit: str = "") -> str:
    """"7.18 ± 0.4 Earth masses, one of 2 solutions from 7.18 to 9.48"."""
    text = number(of["value"]) + margin(of["value"], of["err_plus"], of["err_minus"]) + unit
    if of["solutions"]:
        n, low, high = (of["solutions"][key] for key in ("n", "low", "high"))
        text += f", one of {n} solutions from {number(low)} to {number(high)}"
    return text


def _numbered(attribute: str, of: dict[str, Any]) -> str:
    """"minimum mass 146.5 ± 2 Earth masses"."""
    name, unit = _QUANTITY[attribute]
    return f"{_KIND_OF.get(of["qualifier"], "")}{name} {_said(of, f" {unit}")}"


_MONTHS = {f"{n:02}": name for n, name in enumerate(month_name) if n}


def _link(text: str, url: str | None) -> str:
    return f'<a href="{escape(url)}">{escape(text)}</a>' if url else escape(text)


def _cited(by: dict[str, Any], *beside: dict[str, Any]) -> str:
    """A paper, with its month where one beside it goes by the same name."""
    name = by["paper"] or "a paper"
    month = _MONTHS.get(by["published"][5:])  # of a few only the year is known
    if month and any(other["paper"] == by["paper"] for other in beside):
        name += f", {month}"
    return _link(name, by["paper_url"])


def _changed(row: dict[str, Any]) -> str:
    before, sigma = row["before"], row["sigma"]
    text = (f"{_numbered(row["attribute"], row)} ({_cited(row, before)}), "
            f"before {_said(before)} ({_cited(before, row)}): "
            f"{"−" if row["change_pct"] < 0 else "+"}{abs(row["change_pct"]):,.1f}%")
    if sigma is None:
        return text
    return f"{text}, {"more than 100" if sigma > 100 else f"{sigma:.1f}"}σ apart"


def _first(row: dict[str, Any]) -> str:
    least = row["minimum"]
    if not least:
        return f"{_numbered(row["attribute"], row)} ({_cited(row)})"
    return (f"{_numbered(row["attribute"], row)} ({_cited(row, least)}); "
            f"before, only a minimum: {_said(least)} ({_cited(least, row)})")


def _new(row: dict[str, Any]) -> str:
    papers = [row, *row["also"]]
    cited = _join([_cited(by, *(p for p in papers if p is not by)) for by in papers])
    numbers = [_numbered(a, row["numbers"][a]) for a in _QUANTITY if a in row["numbers"]]
    return f"{"; ".join(numbers)} ({cited})" if numbers else cited


_LINE = {"changed": _changed, "first": _first, "new": _new}


def _planet(row: dict[str, Any], origin: str) -> str:
    """A planet, with a link when it has an address that lasts. For one without, the page links the
    number of its row, which is another planet's after the next build, and an entry is kept."""
    lasting = row["preferred_id"]
    return _link(row["name"], origin + target_path(lasting) if lasting else None)


def _list(kind: str, rows: list[dict[str, Any]], origin: str) -> str:
    lines = "".join(
        f"<li>{_planet(row, origin)}: {_LINE[kind](row)}</li>\n" for row in rows)
    first = kind == "first"
    return (f"<h3>{_ONE_OF[kind].capitalize()}s{" in the archive" * first}</h3>\n"
            f"{_ONLY_HERE * first}<ul>\n{lines}</ul>\n")


# ---- the feed ------------------------------------------------------------------------------------


def _title(day: dt.date, lists: dict[str, list[dict[str, Any]]]) -> str:
    """"New in NASA's archive on November 19, 2026: 9 changed numbers and 4 new planets"."""
    counted = _join([f"{len(rows)} {_ONE_OF[kind]}{"s" * (len(rows) != 1)}"
                     for kind, rows in lists.items()])
    # or the day of the oldest copy of the archive's table that has them (api/papers.py)
    known = "by" if all(row["corrected"] for rows in lists.values() for row in rows) else "on"
    return f"New in NASA's archive {known} {day:%B} {day.day}, {day.year}: {counted}"


# What XML 1.0 has no way to write, and ElementTree writes all the same. One such character in a
# name, and no reader could read the feed for as long as it is in there.
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _add(parent: ET.Element, tag: str, text: str | None = None, **attributes: str) -> ET.Element:
    element = ET.SubElement(parent, tag, attributes)
    element.text = text and _NOT_XML.sub("", text)
    return element


def _last_word(day: str, lists: dict[str, list[dict[str, Any]]]) -> str:
    """The day of a release, or the last one on which something in it was corrected."""
    return max(day, *(row["redated"] or day for rows in lists.values() for row in rows))


def render(papers: dict[str, Any], origin: str) -> bytes:
    days: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(dict)
    for kind in KINDS:
        for row in papers[kind]:
            days[row["released"]].setdefault(kind, []).append(row)
    updated = {day: _last_word(day, lists) for day, lists in days.items()}
    page = match("/papers")
    address = origin + page["canonical_path"]

    feed = ET.Element("feed", {"xmlns": "http://www.w3.org/2005/Atom", "xml:lang": "en"})
    _add(feed, "id", _ID)
    _add(feed, "title", page["title"])
    _add(feed, "subtitle", page["description"])
    # every feed has a date, also one that is still empty (api.papers.no_papers)
    _add(feed, "updated",
         f"{max(updated.values(), default=dt.datetime.now(dt.UTC).date())}T00:00:00Z")
    _add(feed, "link", rel="self", type="application/atom+xml", href=origin + PATH)
    _add(feed, "link", rel="alternate", type="text/html", href=address)
    _add(feed, "icon", f"{origin}/icon-192.png")
    _add(_add(feed, "author"), "name", "ExoDossier")
    for day, lists in sorted(days.items(), reverse=True):
        entry = _add(feed, "entry")
        _add(entry, "id", f"{_ID}/{day}")
        _add(entry, "title", _title(dt.date.fromisoformat(day), lists))
        _add(entry, "updated", f"{updated[day]}T00:00:00Z")
        _add(entry, "link", rel="alternate", type="text/html",
             href=f"{address}?tab={next(iter(lists))}")
        _add(entry, "content", "".join(_list(kind, rows, origin) for kind, rows in lists.items()),
             type="html")
    return ET.tostring(feed, encoding="utf-8", xml_declaration=True)
