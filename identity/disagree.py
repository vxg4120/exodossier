"""What counts as a disagreement between the sources: the one copy of the rule.

Every claim stays in the graph and on the page. Some say nothing that another source could
contradict, so they do not count when the site counts, lists and flags disagreements, and they do
not become the value shown first while another claim exists (identity/resolve.py). Each has a
reason, which the API gives a claim as ``set_aside``:

  solution_label    NASA's per-publication table (ps) labels every set of values it holds, and
                    some of those sets were published for a "candidate". The label describes the
                    set, not the planet: when ps also has a confirmed row for the planet, that
                    row is NASA's verdict and the label is no second opinion.
  community_report  ExoFOP's community list (CTOI) holds signals as its members reported them, and
                    a report says "candidate". Where any list says more about the signal, before
                    or after, the report is no dispute with it: 201 planets that every other list
                    confirms were in dispute over nothing else.
  superseded_table  a ps row copied from a KOI table that NASA has since replaced (Q1-Q8, Q1-Q12,
                    Q1-Q16 and Q1-Q17 DR24). DR24 gave Kepler-1999 b 4,283 Earth radii; the table
                    that replaced it says 3.29. The composite's values count wherever NASA took
                    them from: they are its pick of today.
  tess_default      exactly 5,780 K, the Sun's temperature, which the TOI lists fill in for a star
                    they have no temperature for (TRAPPIST-1, which papers give 2,566 K). ps
                    repeats it in the rows it takes from ExoFOP.
  larger_than_sun   a planet radius larger than the Sun's (109.1 Earth radii), which no planet has:
                    a failed fit, or the dip of another star. Young planets seen directly reach 87
                    Earth radii, so the line is not drawn lower.

A claim with a qualifier (a limit, a minimum mass, a value the Archive calculated: migration 0008)
does not count either. The qualifier says why, so its ``set_aside`` is empty like that of a claim
that counts.

And one reference does not disagree with itself. When a paper gives several solutions of the same
data, ps holds them all and the composite table takes one of them: two sources, but the claims that
count all cite one paper (``REFERENCE``), so there is nobody to disagree with it.

The reasons are SQL, because the counts and the lists are; a query that hands claims to Python
selects the same expression, so no reader decides for itself.

How sure a disagreement is, is another question. 1.2 and 1.4 Earth radii contradict each other when
each is good to 0.02, and not when each is good to 0.2. So a disagreement about a number also has a
``tension``: of the claims by different references that are too far apart, the two that their
margins explain least, and how many sigma they are apart. A sigma is the root of the sum of the
squares of the margins that face each other, the upper one of the lower value and the lower one of
the higher. Astronomers take 3 of them and more for a gap that the margins do not explain. It
decides nothing about what is counted and listed here: a margin holds what a fit could not tell,
and not what its authors got wrong.

"Too far apart" is the threshold of the attribute, for the two as for the whole (``too_far``). Two
periods good to a second can be ten sigma apart and the same to anyone who points a telescope.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import NamedTuple

# A source_assertion.value is TEXT; only cast the ones that look numeric. Anchored, allows an
# optional minus, a decimal point and scientific notation ("1e+04"). The dossier uses this same
# grammar; nonfinite and unsupported forms stay visible as raw claims and do not vote.
NUM_RE = r"^-?[0-9]+\.?[0-9]*([eE][-+]?[0-9]+)?$"

# The verdicts that mean "a catalog has it down as a planet". A controversial planet is one of
# NASA's planets, with a mark that papers have questioned it. An f-string writes the tuple the way
# SQL's IN wants it.
PLANET_VERDICTS = ("CONFIRMED", "KNOWN_PLANET", "CONTROVERSIAL")

_SUPERSEDED_KOI = "Q1-Q(8|12|16) KOI Table|DR24 KOI Table"

# SQL: who stands behind a claim (``sa``): the paper it cites, or a source that cites none.
REFERENCE = "coalesce(sa.source_ref, sa.source)"


def number_set_aside(claim: str = "sa") -> str:
    """SQL: why a numeric claim (``claim``, an alias of source_assertion) does not count, or
    NULL. Holds no ``%``, so it can sit in a query with or without parameters."""
    # inside CASE, because Postgres may otherwise cast a value the regex would have refused
    value = f"CASE WHEN {claim}.value ~ '{NUM_RE}' THEN {claim}.value::numeric END"
    return f"""CASE
        WHEN {claim}.qualifier IS NOT NULL THEN NULL
        WHEN {claim}.source = 'ps' AND {claim}.source_ref ~ '{_SUPERSEDED_KOI}'
            THEN 'superseded_table'
        WHEN {claim}.attribute = 'teff_k' AND {value} = 5780
             AND ({claim}.source IN ('exofop_toi', 'nea_toi')
                  OR ({claim}.source = 'ps' AND {claim}.source_ref ~ 'ExoFOP'))
            THEN 'tess_default'
        WHEN {claim}.attribute = 'planet_radius_re' AND {value} > 109.1
            THEN 'larger_than_sun'
    END"""


def label_set_aside(source: str, canon: str, planet: str | None = None) -> str:
    """SQL: why a disposition claim (its ``source`` and canonical ``canon``) does not count, or
    NULL. A window function, so it goes in a select list; ``planet`` is what the claims of one
    planet share, for a query that reads several."""
    over = f"PARTITION BY {planet}" if planet else ""
    return f"""CASE
        WHEN {source} = 'ps' AND {canon} = 'CANDIDATE'
             AND bool_or({source} = 'ps' AND {canon} IN ('CONFIRMED', 'CONTROVERSIAL'))
                 OVER ({over})
            THEN 'solution_label'
        WHEN {source} = 'exofop_ctoi' AND {canon} = 'CANDIDATE'
             AND bool_or({canon} <> 'CANDIDATE') OVER ({over})
            THEN 'community_report'
    END"""


def set_aside(canon: str) -> str:
    """SQL: why a claim (``sa``) does not count, or NULL, for a query that reads every attribute
    of one planet. ``canon`` is a verdict's canonical word, NULL for a claim about a number."""
    return f"""CASE WHEN sa.attribute = 'disposition'
        THEN {label_set_aside('sa.source', canon)}
        ELSE {number_set_aside()}
    END"""


# Two verdicts are a dispute when they fall in different groups. "Known planet" is how the TOI
# lists say confirmed (it was, before TESS), so the two are one group; every other verdict is a
# group of its own.
def group_sql(canon: str) -> str:
    return f"CASE {canon} WHEN 'KNOWN_PLANET' THEN 'CONFIRMED' ELSE {canon} END"


def groups(verdicts: Iterable[str]) -> set[str]:
    return {"CONFIRMED" if v == "KNOWN_PLANET" else v for v in verdicts}


def too_far(low: Decimal, high: Decimal, threshold: float) -> bool:
    """Whether two numbers are further apart than ``threshold``, as a share of the higher one.
    Cross-multiplied exactly, like SQL's numeric arithmetic: neither a binary float nor Decimal's
    default context may round at the threshold."""
    return high > 0 and Fraction(high) - Fraction(low) > Fraction(high) * Fraction(str(threshold))


# SQL: the tension of the claims that a row holds in the arrays ``vs``, ``ups``, ``downs`` and
# ``refs``, for a LATERAL join in a query with the parameter ``threshold``. A source that gives a
# margin to one side only is taken to mean both. Within the row, so that no plan can compare the
# claims of one planet with those of all others.
TENSION_SQL = """
    SELECT low, low_up, low_down, low_ref, high, high_up, high_down, high_ref,
           round(sigma::numeric, 1) AS sigma
    FROM (
        SELECT a.v AS low, a.up AS low_up, a.down AS low_down, a.ref AS low_ref,
               b.v AS high, b.up AS high_up, b.down AS high_down, b.ref AS high_ref,
               (b.v - a.v)::float8 / sqrt(coalesce(a.up, a.down)::float8 ^ 2
                                          + coalesce(b.down, b.up)::float8 ^ 2) AS sigma
        FROM unnest(vs, ups, downs, refs) a (v, up, down, ref)
        JOIN unnest(vs, ups, downs, refs) b (v, up, down, ref)
             ON b.v > 0 AND b.v - a.v > b.v * %(threshold)s::numeric AND b.ref <> a.ref
    ) pairs
    WHERE sigma IS NOT NULL
    ORDER BY pairs.sigma DESC, low, high, low_ref COLLATE "C", high_ref COLLATE "C" LIMIT 1
"""


class Claim(NamedTuple):
    value: Decimal
    err_plus: Decimal | None
    err_minus: Decimal | None
    reference: str


class Tension(NamedTuple):
    sigma: float
    low: Claim
    high: Claim


def tension(claims: Iterable[Claim], threshold: float) -> Tension | None:
    """What ``TENSION_SQL`` finds, for claims that are already in Python. None when no two of them
    that are too far apart, by different references, have margins."""
    claims = list(claims)
    pairs = []
    for low in claims:
        for high in claims:
            up, down = low.err_plus or low.err_minus, high.err_minus or high.err_plus
            if up and down and high.reference != low.reference and too_far(
                    low.value, high.value, threshold):
                gap = float(high.value - low.value) / math.sqrt(float(up) ** 2 + float(down) ** 2)
                pairs.append((-gap, low.value, high.value, low.reference, high.reference,
                              Tension(_one_decimal(gap), low, high)))
    return min(pairs, key=lambda p: p[:-1])[-1] if pairs else None


def _one_decimal(x: float) -> float:
    """``x`` rounded as Postgres rounds it: by its fifteen decimal digits, and a half upwards."""
    return float(Decimal(f"{x:.15g}").quantize(Decimal("0.1"), ROUND_HALF_UP))
