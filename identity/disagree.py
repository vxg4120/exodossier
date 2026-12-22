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
                    a report says "candidate". Once any list says more about the signal, that is
                    the answer to the report and not a dispute with it: 201 planets that every
                    other list confirms were in dispute over nothing else.
  superseded_table  a ps row copied from a KOI table that NASA has since replaced (Q1-Q8, Q1-Q12,
                    Q1-Q16 and Q1-Q17 DR24). DR24 gave Kepler-1999 b 4,283 Earth radii; the table
                    that replaced it says 3.29. The composite's values count wherever NASA took
                    them from: they are its pick of today.
  tess_default      exactly 5,780 K, the Sun's temperature, which the TOI lists give to a star
                    nobody has measured (TRAPPIST-1 has 2,566 K). ps repeats it in the rows it
                    takes from ExoFOP.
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
"""

from __future__ import annotations

from collections.abc import Iterable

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
