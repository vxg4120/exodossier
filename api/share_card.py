"""The picture a shared link previews with: one card per planet, drawn from its own numbers.

Every page used to preview the same screenshot of the Overview, whatever planet was shared. A
card is built from the facts the page's head is built from (``api.queries.target_head_facts``), so
the picture, the title and the page say the same thing: the planet's name and status, up to four
numbers with what kind of number each is, where the sources disagree, and the planet drawn to
scale beside Earth. A planet nobody has a size for gets its orbit beside Earth's instead. /roman
has a card with its own numbers and the map of the stars it has imaged. Pages without a card of
their own preview ``web/public/og.png``, which scripts/make_og.py draws here.

``card_for`` and ``roman_card`` are pure and decide what a card says; ``draw`` and ``draw_roman``
turn one into a PNG and decide nothing. ``version`` changes only when a card would look different,
so a link preview is fetched again when a value changes and not on every rebuild. The typefaces in
``fonts/`` are the site's.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import pathlib
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

from api.entity_head import LY_PER_PC, _families, _join, fmt, only_source

SIZE = (1200, 630)
DESIGN = 1  # part of every version: raise it when the drawing changes

_FONTS = pathlib.Path(__file__).resolve().parent / "fonts"
_DISPLAY, _MONO, _MONO_BOLD = (
    "Fraunces-SemiBold.ttf", "JetBrainsMono-Regular.ttf", "JetBrainsMono-SemiBold.ttf",
)

# web/src/theme.css
VOID, SURFACE, RULE = "#07090c", "#0d1015", "#262e3b"
INK, DIM, FAINT = "#e6ecf2", "#98a2b3", "#7d8798"
SIGNAL, CONFLICT = "#4da6ff", "#f5a524"
_FAMILY_COLOR = {"NASA": "#4da6ff", "ExoFOP": "#c9a24b", "KOI": "#35d07a"}

# canonical disposition -> (what the card calls it, its colour)
_STATUS = {
    "CONFIRMED": ("Confirmed planet", "#35d07a"),
    "KNOWN_PLANET": ("Known planet", "#4bb8c9"),
    "CONTROVERSIAL": ("Controversial planet", "#c9a24b"),
    "CANDIDATE": ("Planet candidate", "#4da6ff"),
    "AMBIGUOUS": ("Ambiguous candidate", "#c9a24b"),
    "FALSE_POSITIVE": ("False positive", "#c06a54"),
}


@dataclass(frozen=True)
class Fact:
    label: str
    value: str
    unit: str


@dataclass(frozen=True)
class Figure:
    """``size``: the planet beside Earth, ``value`` in Earth radii. ``orbit``: its orbit beside
    Earth's, ``value`` in au. ``estimated``: the value was worked out, not measured."""
    kind: str
    value: float
    estimated: bool


@dataclass(frozen=True)
class Card:
    title: str
    status: str
    status_color: str
    line: str
    facts: tuple[Fact, ...]
    note: str
    disagrees: bool
    families: tuple[str, ...]
    figure: Figure | None


_BOUND = {"upper_limit": "<", "lower_limit": ">"}

# attribute -> its name in "The sources disagree on ...", in the words of the card itself; the
# order is the order they are listed in
_NOTE_WORD = {
    "disposition": "status",
    "planet_radius_re": "radius",
    "period_days": "length of year",
    "teff_k": "star temperature",
    "rstar_rsun": "star radius",
    "depth_ppm": "transit depth",
    "duration_hr": "transit duration",
    "logg": "log g",
    "parallax_mas": "parallax",
    "tmag": "TESS magnitude",
    "vmag": "V magnitude",
}
_NOTE_CHARS = 75  # what the line holds, in a type whose characters are all the same width


def _quantity(facts: dict[str, Any], attribute: str, label: str, unit: str) -> Fact | None:
    value, qualifier = facts.get(attribute), facts["qualifiers"].get(attribute)
    if value is None:
        return None
    if qualifier == "calculated":
        label = f"Est. {label.lower()}"
    elif qualifier == "msini":
        label = f"Min. {label.lower()}"
    if attribute == "period_days" and value >= 1000:
        value, unit = value / 365.25, "years"
    return Fact(label, _BOUND.get(qualifier, "") + _thousands(value), unit)


def _thousands(value: float) -> str:
    text = fmt(value)
    return f"{int(text):,}" if text.isdigit() else text


def _distance(facts: dict[str, Any]) -> Fact | None:
    pc = facts.get("distance_pc")
    if pc is None:
        return None
    return Fact("Distance", _thousands(float(f"{pc * LY_PER_PC:.3g}")), "light-years")


def _figure(facts: dict[str, Any]) -> Figure | None:
    if facts["disposition"] == "FALSE_POSITIVE":
        return None  # there is no planet to draw
    for kind, attribute in (("size", "planet_radius_re"), ("orbit", "semi_major_axis_au")):
        value, qualifier = facts.get(attribute), facts["qualifiers"].get(attribute)
        if value and qualifier not in _BOUND:
            return Figure(kind, value, qualifier == "calculated")
    return None


def _note(facts: dict[str, Any]) -> str:
    words = [w for a, w in _NOTE_WORD.items() if a in facts["conflict_attributes"]]
    if not words:
        only = only_source(facts)
        return (f"One source only: {only}" if only
                else "No disagreement between the sources is recorded")
    # as many of them as fit on the line
    for n in range(len(words), 0, -1):
        rest = [f"{len(words) - n} more"] if n < len(words) else []
        note = f"The sources disagree on {_join([*words[:n], *rest])}"
        if len(note) <= _NOTE_CHARS:
            break
    return note


def card_for(facts: dict[str, Any]) -> Card:
    status, color = _STATUS.get(facts["disposition"], ("No verdict yet", DIM))
    host = facts.get("host")
    found = facts.get("disc_year")
    # nothing orbits the star of a false positive, and a bare number needs the word "star"
    orbits = host and facts["disposition"] != "FALSE_POSITIVE" and not host.startswith("TIC ")
    line = " · ".join(filter(None, (
        host and f"{'orbits' if orbits else 'star'} {host}",
        f"discovered {found}" if found else None,
    )))
    quantities = (
        _quantity(facts, "planet_radius_re", "Radius", "Earth radii"),
        _quantity(facts, "planet_mass_me", "Mass", "Earth masses"),
        _quantity(facts, "period_days", "Year", "days"),
        _distance(facts),
    )
    return Card(
        title=facts["name"],
        status=status,
        status_color=color,
        line=line,
        facts=tuple(q for q in quantities if q),
        note=_note(facts),
        disagrees=bool(facts["conflict_attributes"]),
        families=tuple(_families(facts["claims"])),
        figure=_figure(facts),
    )


@dataclass(frozen=True)
class RomanCard:
    """The card of /roman. The stars of its map are passed to ``draw_roman`` beside it: they move
    only when these numbers do, so the numbers alone make its version."""
    title: str
    line: str
    facts: tuple[Fact, ...]
    note: str


def roman_card(summary: dict[str, Any]) -> RomanCard | None:
    """``summary``: api/roman.summary. None while no exposure is on record: its map would be a
    picture of nothing."""
    coverage, exposures = summary["coverage"], summary["exposures"]
    if not exposures["total"]:
        return None
    found = len(summary["discoveries"])
    return RomanCard(
        title="Roman Space Telescope",
        line="What it has already imaged of this catalog",
        facts=(
            Fact("Stars imaged", f"{coverage['stars_imaged']:,}",
                 f"of {coverage['stars']:,} here"),
            Fact("Their planets", f"{coverage['planets_imaged']:,}", "confirmed"),
            Fact("Exposures", f"{exposures['total']:,}", "public at MAST"),
        ),
        note=(f"It has discovered {found:,} planet{'' if found == 1 else 's'} so far" if found
              else "Planets it discovers appear here once NASA's archive lists them"),
    )


def roman_alt(card: RomanCard) -> str:
    stars, planets, exposures = card.facts
    return (f"{card.title}: {stars.value} {stars.unit.removesuffix(' here')} catalogued stars "
            f"imaged, with {planets.value} confirmed planets around them, in {exposures.value} "
            f"public exposures. {card.note}.")


def alt(card: Card) -> str:
    """What the picture says, for a reader who cannot see it."""
    numbers = ", ".join(f"{f.label.lower()} {f.value} {f.unit}" for f in card.facts)
    numbers = numbers.replace("est. ", "estimated ").replace("min. ", "minimum ")
    numbers = numbers.replace("year ", "a year of ", 1)  # not "year 465 years"
    about = ", ".join(filter(None, (card.status.lower(), *card.line.split(" · "))))
    return ". ".join(filter(None, (f"{card.title}: {about}",
                                   numbers[:1].upper() + numbers[1:], card.note))) + "."


def version(card: Card | RomanCard) -> str:
    text = json.dumps([DESIGN, asdict(card)], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:10]


# ---- drawing ---------------------------------------------------------------------------------

_SS = 2  # drawn at twice the size and scaled down, so circles and hairlines come out smooth
_LEFT, _RIGHT = 64, 1136
_COLUMN = 700  # width of the text column when there is a figure beside it


@lru_cache(maxsize=64)
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(_FONTS / name), size * _SS)


class _Pen:
    """ImageDraw in card pixels, whatever the scale drawn at."""

    def __init__(self) -> None:
        self.image = Image.new("RGB", (SIZE[0] * _SS, SIZE[1] * _SS), VOID)
        self.d = ImageDraw.Draw(self.image)

    def width(self, text: str, font: str, size: int, spacing: float = 0) -> float:
        return _font(font, size).getlength(text) / _SS + spacing * max(len(text) - 1, 0)

    def text(self, x: float, y: float, text: str, font: str, size: int, fill: str,
             anchor: str = "ls", spacing: float = 0) -> None:
        f = _font(font, size)
        if spacing:
            if anchor[0] == "r":
                x -= self.width(text, font, size, spacing)
            elif anchor[0] == "m":
                x -= self.width(text, font, size, spacing) / 2
            for ch in text:
                self.d.text((x * _SS, y * _SS), ch, font=f, fill=fill, anchor="l" + anchor[1])
                x += f.getlength(ch) / _SS + spacing
            return
        self.d.text((x * _SS, y * _SS), text, font=f, fill=fill, anchor=anchor)

    def line(self, x0: float, y0: float, x1: float, y1: float, fill: str, w: float = 1) -> None:
        self.d.line([(x0 * _SS, y0 * _SS), (x1 * _SS, y1 * _SS)], fill=fill,
                    width=max(1, round(w * _SS)))

    def rect(self, x0: float, y0: float, x1: float, y1: float, fill: str) -> None:
        self.d.rectangle([x0 * _SS, y0 * _SS, x1 * _SS - 1, y1 * _SS - 1], fill=fill)

    def disc(self, cx: float, cy: float, r: float, fill: str | None = None,
             outline: str | None = None, w: float = 1) -> None:
        self.d.ellipse([(cx - r) * _SS, (cy - r) * _SS, (cx + r) * _SS, (cy + r) * _SS],
                       fill=fill, outline=outline, width=max(1, round(w * _SS)))

    def ring(self, cx: float, cy: float, r: float, fill: str, w: float, dash: bool = False,
             start: float = 0, end: float = 360) -> None:
        box = [(cx - r) * _SS, (cy - r) * _SS, (cx + r) * _SS, (cy + r) * _SS]
        width = max(1, round(w * _SS))
        if not dash:
            self.d.arc(box, start, end, fill=fill, width=width)
            return
        step = math.degrees(9 / max(r, 1))
        a = start
        while a < end:
            self.d.arc(box, a, min(a + step, end), fill=fill, width=width)
            a += 2 * step

    def png(self, stamp: str = "") -> bytes:
        info = PngInfo()
        if stamp:
            info.add_text("card", stamp)
        out = io.BytesIO()
        self.image.reduce(_SS).save(out, "PNG", pnginfo=info)
        return out.getvalue()


def _fit(pen: _Pen, text: str, font: str, sizes: tuple[int, ...], width: float) -> int:
    for size in sizes:
        if pen.width(text, font, size) <= width:
            return size
    return sizes[-1]


def _wrap(pen: _Pen, text: str, font: str, size: int, width: float, lines: int) -> list[str]:
    """``text`` in at most ``lines`` lines, the last one cut with an ellipsis if it must be."""
    out, line = [], ""
    for word in text.split(" "):
        trial = f"{line} {word}".strip()
        if pen.width(trial, font, size) <= width or not line:
            line = trial
        else:
            out.append(line)
            line = word
    out.append(line)
    if len(out) > lines:
        out = out[:lines]
        while pen.width(out[-1] + "…", font, size) > width and out[-1]:
            out[-1] = out[-1][:-1]
        out[-1] = out[-1].rstrip(" ,") + "…"
    return out


def _mix(a: str, b: str, t: float) -> str:
    pa, pb = (tuple(int(c[i : i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb, strict=True))


def _globe(pen: _Pen, cx: float, cy: float, r: float, color: str, dashed: bool) -> None:
    """A disc engraved with parallels, brighter on the side the light comes from."""
    pen.disc(cx, cy, r, fill=_mix(VOID, color, 0.16))
    if r > 14:
        gap = max(r / 9, 5)
        n = int(r / gap)
        for i in range(-n, n + 1):
            y = i * gap
            half = math.sqrt(max(r * r - y * y, 0))
            # the lit part of each parallel, then the rest of it in shadow
            edge = cx + half * 0.25
            pen.line(cx - half, cy + y, edge, cy + y, _mix(VOID, color, 0.62), 1.2)
            pen.line(edge, cy + y, cx + half, cy + y, _mix(VOID, color, 0.3), 1.2)
    pen.ring(cx, cy, r, color, 2, dash=dashed)


def _draw_size(pen: _Pen, figure: Figure, name: str) -> None:
    left, right, ground, gap = 800, _RIGHT, 430, 30
    planet, earth = figure.value, 1.0
    k = min(260 / max(planet, earth), (right - left - gap) / (planet + earth))
    dp, de = planet * k, max(earth * k, 5)
    total = dp + gap + de
    x = left + (right - left - total) / 2
    _globe(pen, x + dp / 2, ground - dp / 2, dp / 2, SIGNAL, figure.estimated)
    _globe(pen, x + dp + gap + de / 2, ground - de / 2, de / 2, DIM, False)
    pen.line(left, ground + 10, right, ground + 10, RULE)
    label = name if pen.width(name, _MONO, 18) < 200 else "This planet"
    lx, ex = x + dp / 2, x + dp + gap + de / 2
    lw, ew = pen.width(label, _MONO, 18) / 2, pen.width("Earth", _MONO, 18) / 2
    lx = min(max(lx, left + lw), right - lw - 2 * ew - 24)
    ex = min(max(ex, lx + lw + 24 + ew), right - ew)
    pen.text(lx, ground + 38, label, _MONO, 18, DIM, "ms")
    pen.text(ex, ground + 38, "Earth", _MONO, 18, FAINT, "ms")


def _draw_orbit(pen: _Pen, figure: Figure) -> None:
    left, right, ground = 800, _RIGHT, 430
    k = (right - left - 20) / max(figure.value, 1.0)
    cx, cy = left + 6, ground
    for au, color, w, dash in ((1.0, FAINT, 1.5, True), (figure.value, SIGNAL, 2.5, False)):
        pen.ring(cx, cy, au * k, color, w, dash=dash, start=282, end=360)
    pen.disc(cx, cy, 6, fill="#ffd27a")
    a = math.radians(-34)
    px, py = cx + figure.value * k * math.cos(a), cy + figure.value * k * math.sin(a)
    pen.disc(px, py, 9, fill=SIGNAL)
    pen.line(left, ground + 10, right, ground + 10, RULE)
    pen.text(right, ground + 38, f"{fmt(figure.value)} au", _MONO, 18, DIM, "rs")
    pen.text(left, ground + 38, "dashed: Earth's orbit", _MONO, 18, FAINT)


def _frame(pen: _Pen, families: tuple[str, ...], host: str) -> None:
    """What every card has: the site's name and what it is, the sources, and its address."""
    pen.disc(_LEFT + 7, 58, 7, fill=CONFLICT)
    pen.text(_LEFT + 28, 67, "ExoDossier", _DISPLAY, 28, INK)
    pen.text(_RIGHT, 66, "EXOPLANET CONFLICT EXPLORER", _MONO, 17, FAINT, "rs", spacing=1.6)
    pen.line(_LEFT, 92, _RIGHT, 92, RULE)
    pen.line(_LEFT, 500, _RIGHT, 500, RULE)
    x = _LEFT
    for family in families:
        pen.rect(x, 572, x + 4, 596, _FAMILY_COLOR[family])
        pen.text(x + 14, 590, family, _MONO, 17, DIM)
        x += pen.width(family, _MONO, 17) + 38
    pen.text(_RIGHT, 590, host, _MONO, 19, SIGNAL, "rs")


def _draw_note(pen: _Pen, note: str, marked: bool) -> None:
    pen.rect(_LEFT, 520, _LEFT + 4, 548, CONFLICT if marked else RULE)
    text = _wrap(pen, note, _MONO, 23, _RIGHT - _LEFT - 24, 1)[0]
    pen.text(_LEFT + 20, 542, text, _MONO, 23, INK if marked else DIM)


def draw(card: Card, host: str) -> bytes:
    """The card as a PNG; ``host`` is where the site is served, printed at the bottom right."""
    pen = _Pen()
    _frame(pen, card.families, host)

    column = _COLUMN if card.figure else _RIGHT - _LEFT
    size = _fit(pen, card.title, _DISPLAY, (92, 84, 76, 68, 60, 54), column)
    # a name too long for one line keeps the planet's letter with the word before it
    words = card.title.split(" ")
    title = " ".join(words[:-1]) + "\u00a0" + words[-1] if len(words) > 2 else card.title
    titles = _wrap(pen, title, _DISPLAY, size, column, 2)
    y = 130 + size * 0.86
    for t in titles:
        pen.text(_LEFT, y, t, _DISPLAY, size, INK)
        y += size * 1.02
    y += 52 - size * 1.02

    pen.disc(_LEFT + 7, y - 8, 7, fill=card.status_color)
    pen.text(_LEFT + 26, y, card.status, _MONO_BOLD, 25, card.status_color)
    after = _LEFT + 26 + pen.width(card.status, _MONO_BOLD, 25) + 18
    room = _LEFT + column - after
    # the whole line, or as much of it as fits
    for line in (card.line, card.line.split(" · ")[0]):
        if pen.width(line, _MONO, 25) <= room:
            pen.text(after, y, line, _MONO, 25, DIM)
            break

    step, base = _COLUMN / 4, 416
    for i, f in enumerate(card.facts):
        x = _LEFT + i * step
        pen.text(x, base - 60, f.label.upper(), _MONO, 15, FAINT, spacing=0.6)
        pen.text(x, base, f.value, _DISPLAY,
                 _fit(pen, f.value, _DISPLAY, (52, 46, 40, 34), step - 18), INK)
        pen.text(x, base + 28, f.unit, _MONO, 17, DIM)

    if card.figure and card.figure.kind == "size":
        _draw_size(pen, card.figure, card.title)
    elif card.figure:
        _draw_orbit(pen, card.figure)
    _draw_note(pen, card.note, card.disagrees)
    return pen.png()


def draw_roman(card: RomanCard, field: dict[str, Any], host: str) -> bytes:
    """``field``: one of api/roman.sky's fields, drawn as the page draws it: north up, east to the
    left, the imaged stars in blue over the ones still waiting."""
    pen = _Pen()
    _frame(pen, (), host)
    size, top = 346, 108
    column = _RIGHT - size - 30 - _LEFT
    pen.text(_LEFT, 206, card.title, _DISPLAY,
             _fit(pen, card.title, _DISPLAY, (66, 62, 58), column), INK)
    pen.text(_LEFT, 258, card.line, _MONO, 25, DIM)
    step = column / len(card.facts)
    for i, f in enumerate(card.facts):
        x = _LEFT + i * step
        pen.text(x, 346, f.label.upper(), _MONO, 15, FAINT, spacing=0.6)
        pen.text(x, 406, f.value, _DISPLAY,
                 _fit(pen, f.value, _DISPLAY, (56, 50, 44, 38), step - 18), INK)
        pen.text(x, 434, f.unit, _MONO, 17, DIM)

    left = _RIGHT - size
    k = size / (2 * field["half"])
    for imaged, color in ((False, _mix(VOID, FAINT, 0.62)), (True, SIGNAL)):
        for _, east, north, n in field["stars"]:
            if (n > 0) is imaged:
                pen.disc(left + size / 2 - east * k, top + size / 2 - north * k, 1.3, fill=color)
    caption = f"{field['title']}: {field['imaged']:,} of {len(field['stars']):,} stars"
    pen.text(_RIGHT, top + size + 28, caption, _MONO, 17, DIM, "rs")
    _draw_note(pen, card.note, False)
    return pen.png()


def site_stamp(host: str) -> str:
    """What the committed web/public/og.png must have been drawn for; written into the file, so
    that a test can tell a card left behind by a new design or a move to another address."""
    return f"{DESIGN} {host}"


def draw_site(host: str) -> bytes:
    """The card for every page that has none of its own. It carries no number, so it is never out
    of date: the figure is the site's subject, one planet drawn at three archives' sizes."""
    pen = _Pen()
    families = tuple(_FAMILY_COLOR)
    _frame(pen, families, host)
    y = 218
    for t in ("Where the exoplanet", "archives disagree"):
        pen.text(_LEFT, y, t, _DISPLAY, 74, INK)
        y += 80
    for t in ("Every planet and candidate on record, with what",
              "each source says about it, and where they differ."):
        pen.text(_LEFT, y, t, _MONO, 23, DIM)
        y += 36
    cx, ground = 968, 440
    for family, r in zip(families, (150, 118, 92), strict=True):
        color = _FAMILY_COLOR[family]
        pen.disc(cx, ground - r, r, fill=_mix(VOID, color, 0.1))
        pen.ring(cx, ground - r, r, color, 2.5)
        pen.text(cx, ground - 2 * r + 25, family, _MONO, 17, color, "ms")
    pen.line(800, ground + 10, _RIGHT, ground + 10, RULE)
    _draw_note(pen, "One planet, three archives, three sizes", True)
    return pen.png(site_stamp(host))
