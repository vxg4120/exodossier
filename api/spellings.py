"""How people write a planet, a star or a catalog number, and how the catalogs write it.

The graph keeps every name as its source spells it: "Kepler-452 b", "51 Peg b", "TOI-700 d",
"700.01" for a TOI, "K00752.01" for a KOI, "278892590" for a TIC number. People type
"Kepler-452b", "51 Pegasi b", "TOI 700 d", "TOI-700.01", "KOI-752.01" and "TIC278892590", and
they paste hyphens that are not hyphens. ``readings`` lists what a typed text can mean, the text
as it stands first. Search and the resolver behind every address (api/queries.py) go down that
list.

Pure: no database, and nothing imported from the rest of the package, so any module can use it.
"""

from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

# The planets people search for by name (the /planets page, api/famous.py), as NASA spells them
# (pl_name), each with the spellings people search for.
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

# Neighbors of the Sun and what NASA's planet names call them, whatever the planet. They are found
# without their apostrophe too, which is how the fourth one comes to be in the list. The last two
# are a white dwarf and a pulsar as papers shorten them.
STARS = {"Proxima": "Proxima Cen", "Barnard's Star": "Barnard", "Kapteyn's Star": "Kapteyn",
         "Teegarden's Star": "Teegarden's Star",
         "WD 1856": "WD 1856+534", "PSR 1257+12": "PSR B1257+12"}

# A constellation as the full name of a star has it, and the IAU's abbreviation, which is what
# the catalogs write: Beta Pictoris b is "bet Pic b".
CONSTELLATIONS = {
    "Andromedae": "And", "Antliae": "Ant", "Apodis": "Aps", "Aquarii": "Aqr", "Aquilae": "Aql",
    "Arae": "Ara", "Arietis": "Ari", "Aurigae": "Aur", "Bootis": "Boo", "Caeli": "Cae",
    "Camelopardalis": "Cam", "Cancri": "Cnc", "Canum Venaticorum": "CVn", "Canis Majoris": "CMa",
    "Canis Minoris": "CMi", "Capricorni": "Cap", "Carinae": "Car", "Cassiopeiae": "Cas",
    "Centauri": "Cen", "Cephei": "Cep", "Ceti": "Cet", "Chamaeleontis": "Cha", "Circini": "Cir",
    "Columbae": "Col", "Comae Berenices": "Com", "Coronae Australis": "CrA",
    "Coronae Borealis": "CrB", "Corvi": "Crv", "Crateris": "Crt", "Crucis": "Cru",
    "Cygni": "Cyg", "Delphini": "Del", "Doradus": "Dor", "Draconis": "Dra", "Equulei": "Equ",
    "Eridani": "Eri", "Fornacis": "For", "Geminorum": "Gem", "Gruis": "Gru", "Herculis": "Her",
    "Horologii": "Hor", "Hydrae": "Hya", "Hydri": "Hyi", "Indi": "Ind", "Lacertae": "Lac",
    "Leonis": "Leo", "Leonis Minoris": "LMi", "Leporis": "Lep", "Librae": "Lib", "Lupi": "Lup",
    "Lyncis": "Lyn", "Lyrae": "Lyr", "Mensae": "Men", "Microscopii": "Mic", "Monocerotis": "Mon",
    "Muscae": "Mus", "Normae": "Nor", "Octantis": "Oct", "Ophiuchi": "Oph", "Orionis": "Ori",
    "Pavonis": "Pav", "Pegasi": "Peg", "Persei": "Per", "Phoenicis": "Phe", "Pictoris": "Pic",
    "Piscium": "Psc", "Piscis Austrini": "PsA", "Puppis": "Pup", "Pyxidis": "Pyx",
    "Reticuli": "Ret", "Sagittae": "Sge", "Sagittarii": "Sgr", "Scorpii": "Sco",
    "Sculptoris": "Scl", "Scuti": "Sct", "Serpentis": "Ser", "Sextantis": "Sex", "Tauri": "Tau",
    "Telescopii": "Tel", "Trianguli": "Tri", "Trianguli Australis": "TrA", "Tucanae": "Tuc",
    "Ursae Majoris": "UMa", "Ursae Minoris": "UMi", "Velorum": "Vel", "Virginis": "Vir",
    "Volantis": "Vol", "Vulpeculae": "Vul",
}

# Each Greek letter, its name, and the name as the catalogs shorten it.
GREEK = (
    ("α", "alpha", "alf"), ("β", "beta", "bet"), ("γ", "gamma", "gam"), ("δ", "delta", "del"),
    ("ε", "epsilon", "eps"), ("ζ", "zeta", "zet"), ("η", "eta", "eta"), ("θ", "theta", "tet"),
    ("ι", "iota", "iot"), ("κ", "kappa", "kap"), ("λ", "lambda", "lam"), ("μ", "mu", "mu"),
    ("ν", "nu", "nu"), ("ξ", "xi", "xi"), ("ο", "omicron", "omi"), ("π", "pi", "pi"),
    ("ρ", "rho", "rho"), ("σ", "sigma", "sig"), ("τ", "tau", "tau"), ("υ", "upsilon", "ups"),
    ("φ", "phi", "phi"), ("χ", "chi", "chi"), ("ψ", "psi", "psi"), ("ω", "omega", "ome"),
)


class Reading(NamedTuple):
    """One thing that a typed text can mean.

    ``keys`` are looked up among the names without case, blanks and hyphens: ``squash``, the form
    of every name that the ``search_key`` columns hold. There is one key, or one for each planet
    that a system can have, and then the first of them that is stored counts, as the name of a
    planet with its letter. ``text`` narrows it to the names spelled like that, but for case, and
    ``id_type`` to the numbers of one catalog."""

    keys: tuple[str, ...]
    text: str | None = None
    id_type: str | None = None


# The hyphens and apostrophes that web pages and phones put in place of the plain ones, and
# characters nobody sees: a soft hyphen, a zero-width blank, a word joiner, a byte-order mark. And
# the one letter of a planet's name that is two in NASA's: Ægir is AEgir there (eps Eri b).
_PLAIN = (
    dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"), "-")
    | dict.fromkeys(map(ord, "\u2018\u2019\u02bb\u02bc\u2032`"), "'")
    | dict.fromkeys(map(ord, "\u00ad\u200b\u2060\ufeff"))
    | {ord("Æ"): "AE", ord("æ"): "ae"}
)


def fold(text: str) -> str:
    """The text in plain characters: one kind of hyphen, single blanks, no accents ("Boötis"),
    raised digits as digits ("Gamma¹ Leonis")."""
    plain = unicodedata.normalize("NFKD", text).translate(_PLAIN)
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())


def squash(text: str) -> str:
    """The text without case, blanks and hyphens. The ``search_key`` columns are filled by the
    same rule in SQL (db/migrations/0012_search_key.sql): change both or neither."""
    return text.lower().replace(" ", "").replace("-", "")


_CATALOG_PREFIX = re.compile(
    r"(?:tic|kic|epic)[\s-]*(?=\d)|gaia[\s-]*(?:dr\d[\s-]*)?(?=\d{6})", re.I)


def strip_catalog_prefix(q: str) -> str:
    """"TIC 278892590" / "tic-278892590" -> "278892590": a number is stored bare, so what is
    typed of it is looked for bare. "Gaia-4 b" is a planet's name and keeps its first word."""
    q = q.strip()
    prefix = _CATALOG_PREFIX.match(q)
    return q[prefix.end():] if prefix else q


_ALIASES = {squash(alias): squash(name) for name, aliases in FAMOUS for alias in aliases}
_SHORT_STARS = {squash(typed): squash(short) for name, short in STARS.items()
                for typed in (name, name.replace("'", ""))}
_SHORT_PLACES = {squash(name): squash(short) for name, short in CONSTELLATIONS.items()}
_SHORT_LETTERS = {name: short for _letter, name, short in GREEK}
_LETTER_NAMES = str.maketrans({letter: name for letter, name, _short in GREEK} | {"ς": "sigma"})


def _one_of(words) -> str:
    return "|".join(map(re.escape, sorted(words, key=len, reverse=True)))


# After the constellation come at most three letters: the star's in a pair and the planet's.
_PLACE = re.compile(rf"(?<=.)({_one_of(_SHORT_PLACES)})(?=[a-z]{{0,3}}$)")
_LETTER = re.compile(rf"({_one_of(_SHORT_LETTERS)})"
                     rf"(?=[0-9]?(?:{_one_of(_SHORT_PLACES.values())})[a-z]{{0,3}}$)")
_STAR = re.compile(rf"({_one_of(_SHORT_STARS)})(?=[a-z]?$)")
_GLIESE = re.compile(r"(?:gliese|gl|gj)(?=[0-9])")


def _catalog_keys(key: str) -> list[str]:
    """What the catalogs call the name ``key`` (squashed), if they call it something else."""
    if key in _ALIASES:
        return [_ALIASES[key]]
    if _GLIESE.match(key):  # the catalogs write both, each for some of the stars
        return [_GLIESE.sub(prefix, key, count=1) for prefix in ("gj", "gl")]
    key = _PLACE.sub(lambda m: _SHORT_PLACES[m[1]], key.translate(_LETTER_NAMES))
    for pattern, short in ((_LETTER, _SHORT_LETTERS), (_STAR, _SHORT_STARS)):
        if m := pattern.match(key):
            key = short[m[1]] + key[m.end():]
    return [key]


# A name made of coordinates has a sign between two numbers, or after BD: PSR B1257+12, BD+20 2457.
# People type a blank for the plus, and a link turns one into the other ("?q=BD+20 2457"). A minus
# needs no such rule, because hyphens and blanks count for nothing in a key.
_PLUS = re.compile(r"(?:(?<=[0-9])|(?<=^BD)) (?=[0-9])", re.I)


def _with_a_plus(plain: str) -> list[str]:
    """``plain`` with a plus for a blank, as keys. No name has more than two such blanks."""
    signed = (squash(f"{plain[:m.start()]}+{plain[m.end():]}")
              for m in list(_PLUS.finditer(plain))[:2])
    return [k for key in signed for k in dict.fromkeys((key, *_catalog_keys(key)))]


# What the planets of one star are told apart by: the letter after its name, or the decimals of
# its TOI or KOI number.
_LETTERS = tuple("bcdefghijklmnopqrstuvwxyz")
_DECIMALS = tuple(f"{n:02d}" for n in range(1, 100))

_SIGNAL_NUMBER = re.compile(
    r"(?:(c?toi)[ -]*|(koi)[ -]*k?)([0-9]{1,20})(?:\.([0-9]{1,2}))?", re.I)
_STAR_NUMBER = re.compile(r"(tic|kic|epic|gaia(?: ?dr ?3)?)[ -]*([0-9]{1,20})", re.I)


def _number(text: str) -> Reading | None:
    """A number with its catalog's name before it, as that catalog's numbers are stored. A bare
    number has no reading: it can be a TIC, a KIC or a TOI, and a guess would open some planet."""
    if m := _SIGNAL_NUMBER.fullmatch(text):
        toi, koi, digits, planet = m.groups()
        system = f"k{int(digits):05d}." if koi else f"{int(digits)}."
        planets = (planet,) if planet else _DECIMALS
        return Reading(tuple(system + p for p in planets), id_type=(koi or toi).lower())
    if m := _STAR_NUMBER.fullmatch(text):
        catalog, number = m[1].lower(), str(int(m[2]))
        if catalog.startswith("gaia"):  # the one that is stored with its name
            return Reading((squash(f"Gaia DR3 {number}"),), id_type="gaia_dr3")
        return Reading((number,), id_type=catalog)
    return None


def readings(text: str) -> list[Reading]:
    """Everything ``text`` can mean, in the order to try it; nothing for an empty text.

    The text as typed comes first, so that no other rule can take a name that is stored. Then the
    same in plain characters, the name the catalogs use, the number in its own catalog, the text
    without blanks and hyphens, and the same with a plus sign for a blank. What names a system by
    its planets comes last. "TOI 700" is the star TOI-700, and only a star without such a name is
    found by the number alone. "Kepler-90" is no star's name in the graph, which calls it KOI-351,
    but its planets are Kepler-90 b to i."""
    typed, plain = unicodedata.normalize("NFC", text).strip(), fold(text)
    key = squash(plain)
    if not key or "\0" in text:  # no name holds a NUL character, and Postgres refuses to be asked
        return []
    out = [Reading((squash(typed),), text=typed)]
    if plain != typed:
        out.append(Reading((key,), text=plain))
    names = [k for k in _catalog_keys(key) if k != key]
    out += [Reading((k,)) for k in names]
    number = _number(plain)
    if number and len(number.keys) == 1:
        out.append(number)
    out.append(Reading((key,)))
    signed = _with_a_plus(plain)
    out += [Reading((k,)) for k in signed]
    if number and len(number.keys) > 1:
        out.append(number)
    return out + [Reading(tuple(k + letter for letter in _LETTERS)) for k in (*names, key, *signed)]
