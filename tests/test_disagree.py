"""What counts as a disagreement (identity/disagree.py), from the archive's row to the list, the
count, the planet's page, the page's head, the sitemap and the resolved value.

Every rule is planted next to the case it must not swallow: a claim that does not count stays on the
page with the reason, and a real dispute stays a dispute.
"""

import html
import json
import pathlib
import random
from collections import defaultdict
from decimal import Decimal

import pytest
from psycopg.rows import dict_row

from api import entity_head, queries, roman
from identity import assertions, build, resolve
from identity.disagree import Claim, tension
from tests.archive_rows import CALCULATED, land, paper

DOE, ROE = paper("Doe et al. 2027"), paper("Roe et al. 2028")
HOST = {"hostname": "Test-1", "tic_id": "TIC 990000001", "ra": "10", "dec": "20"}
PLANET = {**HOST, "pl_name": "Test-1 b", "pl_orbper": "4"}
CONFIRMED = {**PLANET, "soltype": "Published Confirmed", "default_flag": "1", "pl_refname": DOE}
TOI = {"toi": "9001.01", "tid": "990000001", "ra": "10", "dec": "20", "pl_orbper": "4"}
KOI = {"kepoi_name": "K09001.01", "kepid": "9900001", "ra": "10", "dec": "20", "koi_period": "4"}
CTOI = {"CTOI": "990000001.01", "TIC ID": "990000001", "Period (days)": "4"}


@pytest.fixture
def built(empty_catalog):
    """Lands rows by table, builds the graph from them (after ``first``, an SQL statement), and
    hands back the connection as the API reads it, with the build's own report."""
    def _built(first=None, **tables):
        for table, rows in tables.items():
            land(empty_catalog, table, *(rows if isinstance(rows, list) else [rows]))
        if first:
            empty_catalog.execute(first)
        build.build(empty_catalog)
        assertions.extract(empty_catalog)
        stats = resolve.resolve(empty_catalog)
        empty_catalog.row_factory = dict_row
        return empty_catalog, stats
    return _built


def _said(target, attribute) -> set[tuple]:
    """{(source, value, why it does not count)} of one attribute on a planet's page."""
    group = next(a for a in target["attributes"] if a["attribute"] == attribute)
    return {(a["source"], a["value"], a["set_aside"]) for a in group["assertions"]}


def _disputed(conn, attribute, ident="Test-1 b") -> bool:
    """Whether the sources disagree, once every reader of the rule has said the same."""
    ctype = next(t for t, spec in queries.CONFLICT_TYPES.items() if spec["attribute"] == attribute)
    page = queries.resolve_target(conn, ident)
    said = {
        "page": attribute in page["conflict_attributes"],
        "head": attribute in queries.target_head_facts(conn, ident)["conflict_attributes"],
        "agent": attribute in queries.target_conflicts(conn, ident)["conflict_attributes"],
        "list": page["candidate"]["candidate_id"] in {
            r["candidate_id"] for r in queries.list_conflicts(conn, ctype)["rows"]},
        "count": queries.catalog_stats(conn)["conflicts"][ctype] == 1,
    }
    assert len(set(said.values())) == 1, said
    return said["page"]


def _edition(name: str) -> str:
    """A catalog as ps cites it."""
    return f"<a refstr={name.upper().replace(' ', '_')} href=/docs/x.html target=ref> {name} </a>"


# ---- the verdict -----------------------------------------------------------------------------


@pytest.mark.db
def test_a_label_on_one_set_of_values_is_no_second_opinion(built):
    """Kepler-20 b has fifteen rows in ps, under eight labels. A label says where its set of values
    comes from, and three quarters of the list were planets whose own rows carry two of them."""
    conn, _ = built(
        ps=[CONFIRMED, {**PLANET, "soltype": "Published Candidate", "pl_refname": ROE},
            {**PLANET, "soltype": "Kepler Project Candidate (q1_q12_koi)", "pl_refname": ROE}],
        pscomppars=PLANET)
    assert not _disputed(conn, "disposition")
    assert _said(queries.resolve_target(conn, "Test-1 b"), "disposition") == {
        ("ps", "Published Confirmed", None), ("pscomppars", "CONFIRMED", None),
        ("ps", "Published Candidate", "solution_label"),
        ("ps", "Kepler Project Candidate (q1_q12_koi)", "solution_label")}


@pytest.mark.db
def test_a_candidate_in_another_list_still_is_a_second_opinion(built):
    conn, _ = built(ps=[CONFIRMED, {**PLANET, "soltype": "Published Candidate"}],
                    toi={**TOI, "tfopwg_disp": "PC"})
    assert _disputed(conn, "disposition")
    (row,) = queries.list_conflicts(conn, "disposition")["rows"]
    assert row["dispositions"] == ["CANDIDATE", "CONFIRMED"]
    assert row["by_source"] == [{"source": "nea_toi", "disposition": "CANDIDATE"},
                                {"source": "ps", "disposition": "CONFIRMED"}]


@pytest.mark.db
@pytest.mark.parametrize("word, table", [
    ("Published Candidate", "Roe et al. 2028"),
    ("Kepler Project Candidate (q1_q8_koi)", "Q1-Q8 KOI Table"),
])
def test_a_planet_that_ps_only_calls_a_candidate_is_a_candidate_to_it(built, word, table):
    """Without a confirmed row the label is all that ps says, so it counts."""
    conn, _ = built(ps={**PLANET, "soltype": word, "pl_refname": _edition(table)},
                    toi={**TOI, "tfopwg_disp": "FP"})
    assert _disputed(conn, "disposition")
    assert _said(queries.resolve_target(conn, "Test-1 b"), "disposition") == {
        ("ps", word, None), ("nea_toi", "FP", None)}


@pytest.mark.db
@pytest.mark.parametrize("others, ident", [
    ({"ps": CONFIRMED}, "Test-1 b"),
    ({"toi": {**TOI, "tfopwg_disp": "FP"}}, "TOI 9001.01"),
    ({"toi": {**TOI, "tfopwg_disp": "APC"}}, "TOI 9001.01"),
], ids=["confirmed", "ruled-out", "ambiguous"])
def test_a_report_in_the_community_list_is_no_verdict(built, others, ident):
    """A member of the community reports a signal, and the list calls it a candidate from then on.
    274 of the 473 disputes on the live site were such a report and what became of it."""
    conn, _ = built(exofop_ctoi={**CTOI, "User Disposition": "PC"}, **others)
    assert not _disputed(conn, "disposition", ident)
    said = _said(queries.resolve_target(conn, ident), "disposition")
    assert ("exofop_ctoi", "PC", "community_report") in said and len(said) == 2


@pytest.mark.db
@pytest.mark.parametrize("report, tess, disputed", [("PC", "PC", False), ("FP", "PC", True)])
def test_a_report_counts_while_no_list_says_more(built, report, tess, disputed):
    """Beside another "candidate" it is no less of one, and a member who rules a signal out has
    judged it."""
    conn, _ = built(exofop_ctoi={**CTOI, "User Disposition": report},
                    toi={**TOI, "tfopwg_disp": tess})
    assert _disputed(conn, "disposition", "TOI 9001.01") is disputed
    assert _said(queries.resolve_target(conn, "TOI 9001.01"), "disposition") == {
        ("exofop_ctoi", report, None), ("nea_toi", tess, None)}


@pytest.mark.db
def test_a_known_planet_is_a_confirmed_one_under_another_name(built):
    """The TESS lists say "known planet" of the ones confirmed before TESS flew: hundreds of planets
    were in dispute over the word. Each source keeps its own."""
    conn, _ = built(ps=CONFIRMED, toi={**TOI, "tfopwg_disp": "KP"})
    assert not _disputed(conn, "disposition")
    words = {a["canonical_disposition"] for g in queries.resolve_target(conn, "Test-1 b")[
        "attributes"] if g["attribute"] == "disposition" for a in g["assertions"]}
    assert words == {"CONFIRMED", "KNOWN_PLANET"}


@pytest.mark.db
def test_a_false_positive_against_a_known_planet_is_still_the_dramatic_kind(built):
    conn, _ = built(toi={**TOI, "tfopwg_disp": "KP"},
                    cumulative={**KOI, "koi_disposition": "FALSE POSITIVE"})
    assert _disputed(conn, "disposition", "TOI 9001.01")
    (row,) = queries.list_conflicts(conn, "disposition")["rows"]
    assert row["dramatic"] and row["dispositions"] == ["FALSE_POSITIVE", "KNOWN_PLANET"]
    # the TESS working group's word comes before the KOI table's, as precedence.yml always said
    assert row["resolved"] == "KNOWN_PLANET"


@pytest.mark.db
@pytest.mark.parametrize("before", [
    None, "UPDATE raw_pscomppars SET extra = extra - 'pl_controv_flag'",
], ids=["both-tables", "a-composite-from-before-the-mark"])
def test_a_planet_that_papers_have_questioned_is_controversial(built, before):
    """NASA lists it as a planet and marks it. The composite's claim said CONFIRMED and ps's said
    ambiguous, so all 59 disagreed with themselves. The composite rows a database holds on the day
    of the deploy do not have the mark: ps answers for them."""
    conn, _ = built(first=before, ps={**CONFIRMED, "pl_controv_flag": "1"},
                    pscomppars={**PLANET, "pl_controv_flag": "1"},
                    cumulative={**KOI, "koi_disposition": "CONFIRMED"})
    page = queries.resolve_target(conn, "Test-1 b")
    assert page["candidate"]["disposition"] == "CONTROVERSIAL"
    assert _said(page, "disposition") == {
        ("ps", "CONTROVERSIAL", None), ("pscomppars", "CONTROVERSIAL", None),
        ("koi", "CONFIRMED", None)}
    # the KOI table does not carry the mark: a dispute, and not the dramatic kind
    assert _disputed(conn, "disposition")
    assert queries.list_conflicts(conn, "disposition")["rows"][0]["dramatic"] is False


@pytest.mark.db
def test_a_controversial_planet_counts_as_one_wherever_planets_do(built):
    conn, _ = built(ps={**CONFIRMED, "pl_controv_flag": "1"},
                    pscomppars={**PLANET, "pl_controv_flag": "1"})
    assert not _disputed(conn, "disposition")
    assert [(r["name"], r["reason"]) for r in queries.sitemap_targets(conn)] == [
        ("Test-1 b", "confirmed")]
    conn.execute("INSERT INTO star_roman (star_id, n_exposures, first_at, last_at, exposure_s, "
                 "filters, programs, pointing_ids, detectors) SELECT star_id, 1, now(), now(), 1, "
                 "'{F146}', '[]', '{1}', '{1}' FROM star")
    assert roman.targets(conn, "planets", 10, 0)["total"] == 1
    assert roman.targets(conn, "candidates", 10, 0)["total"] == 0
    covered = roman.summary(conn)["coverage"]
    assert (covered["planets"], covered["planets_imaged"], covered["hosts_imaged"]) == (1, 1, 1)


@pytest.mark.db
def test_every_word_a_source_uses_has_a_meaning_or_is_reported(built):
    """The six labels of rows copied from a KOI table had none, and nobody was told: a planet's
    verdict was settled by its first source before the others were read."""
    editions = ("q1_q8", "q1_q12", "q1_q16", "q1_q17_dr24", "q1_q17_dr25", "q1_q17_dr25_sup")
    labels = [f"Kepler Project Candidate ({edition}_koi)" for edition in editions]
    conn, stats = built(
        ps=[CONFIRMED, *({**PLANET, "soltype": word} for word in [*labels, "Published Rumour"])],
        pscomppars=PLANET)
    assert stats["unmapped_dispositions"] == [("ps", "Published Rumour")]
    meaning = {a["value"]: a["canonical_disposition"] for g in queries.resolve_target(
        conn, "Test-1 b")["attributes"] if g["attribute"] == "disposition"
        for a in g["assertions"]}
    assert {meaning[label] for label in labels} == {"CANDIDATE"}
    assert meaning["Published Rumour"] is None


# ---- numbers ---------------------------------------------------------------------------------


_RADIUS_CASES = {
    # DR24 gave Kepler-1999 b 4,283 Earth radii, and the table that replaced it 3.29
    "a replaced KOI table": (_edition("Q1-Q17 DR24 KOI Table"), "33", "superseded_table"),
    "an older one": (_edition("Q1-Q12 KOI Table"), "33", "superseded_table"),
    "the KOI table of today": (_edition("Q1-Q17 DR25 KOI Table"), "33", None),
    "a failed fit": (ROE, "110", "larger_than_sun"),
    # young planets seen directly are that large (HR 8799, GQ Lup)
    "a planet of 87 Earth radii": (ROE, "87", None),
}


@pytest.mark.db
@pytest.mark.parametrize("case", _RADIUS_CASES)
def test_which_radius_can_disagree(built, case):
    ref, radius, why = _RADIUS_CASES[case]
    conn, _ = built(ps=[{**CONFIRMED, "pl_rade": "3.3"},
                        {**PLANET, "pl_rade": radius, "pl_refname": ref}],
                    pscomppars={**PLANET, "pl_rade": "3.3"})
    assert ("ps", radius, why) in _said(queries.resolve_target(conn, "Test-1 b"),
                                        "planet_radius_re")
    assert _disputed(conn, "planet_radius_re") is (why is None)


_TEFF_CASES = {
    "the default of a TOI list": ({"st_teff": "5780"}, None, True),
    "another temperature there": ({"st_teff": "5781"}, None, False),
    "the default, copied into ps": (None, _edition("ExoFOP-TESS TOI"), True),
    "5,780 K in a paper": (None, ROE, False),
}


@pytest.mark.db
@pytest.mark.parametrize("case", _TEFF_CASES)
def test_the_suns_temperature_is_what_tess_writes_for_a_star_nobody_measured(built, case):
    """TRAPPIST-1 has 2,566 K. Its 5,780 opened the list of temperatures in dispute."""
    toi, ref, default = _TEFF_CASES[case]
    tables = {"ps": [{**CONFIRMED, "st_teff": "2566"}], "pscomppars": {**PLANET, "st_teff": "2566"}}
    if toi:
        tables["toi"] = {**TOI, **toi}
    else:
        tables["ps"].append({**PLANET, "st_teff": "5780", "pl_refname": ref, "st_refname": ref})
    conn, _ = built(**tables)
    said = {(value, why) for _source, value, why in _said(
        queries.resolve_target(conn, "Test-1 b"), "teff_k")}
    hot = toi["st_teff"] if toi else "5780"
    assert said == {("2566", None), (hot, "tess_default" if default else None)}
    assert _disputed(conn, "teff_k") is not default


@pytest.mark.db
def test_a_claim_that_does_not_count_wins_only_when_it_is_the_only_one(built):
    """The first planet has better claims, from sources that come later in the order; the second
    has nothing else, and keeps what there is."""
    old, sun = _edition("Q1-Q16 KOI Table"), _edition("ExoFOP-TESS TOI")
    second = {"pl_name": "Test-2 b", "hostname": "Test-2", "tic_id": "TIC 990000002", "ra": "50",
              "pl_orbper": "9"}
    conn, _ = built(
        ps=[{**CONFIRMED, "pl_rade": "33", "pl_refname": old, "st_teff": "5780", "st_refname": sun},
            {**CONFIRMED, **second, "pl_rade": "4283", "st_teff": "5780", "st_refname": sun}],
        toi={**TOI, "pl_rade": "3.3", "st_teff": "3100"})
    resolved = {r["canonical_name"]: (float(r["planet_radius_re"]), float(r["teff_k"]))
                for r in conn.execute("SELECT c.canonical_name, c.planet_radius_re, s.teff_k "
                                      "FROM candidate c JOIN star s USING (star_id)")}
    assert resolved == {"Test-1 b": (3.3, 3100), "Test-2 b": (4283, 5780)}


# ---- who is credited, and whose star it is ---------------------------------------------------


@pytest.mark.db
def test_a_magnitude_cites_its_own_catalog(built):
    """51 Peg's TESS magnitude was credited to Mayor & Queloz 1995, 23 years before TESS flew: ps
    cites the star's paper and the system's magnitudes apart."""
    conn, _ = built(ps={**CONFIRMED, "sy_tmag": "4.98", "sy_vmag": "5.45", "st_teff": "5793",
                        "st_refname": DOE, "sy_refname": paper("TICv8")})
    cited = {r["attribute"]: r["source_ref"] for r in conn.execute(
        "SELECT attribute, source_ref FROM source_assertion WHERE star_id IS NOT NULL")}
    assert cited == {"teff_k": DOE, "tmag": paper("TICv8"), "vmag": paper("TICv8")}


@pytest.mark.db
@pytest.mark.parametrize("arrive", [1, -1], ids=["in-order", "reversed"])
def test_a_page_shows_its_star_as_its_own_row_has_it(built, arrive):
    """The composite describes a star once per planet: HR 8799 with 7,205 K in the row of b and
    7,400 K in the row of e. Every page showed whichever row had come last."""
    rows = [{**PLANET, "pl_name": f"Test-1 {letter}", "pl_orbper": period, "st_teff": teff}
            for letter, period, teff in (("b", "4", "7205"), ("c", "9", "7300"),
                                         ("e", "20", "7400"))]
    conn, _ = built(pscomppars=rows[::arrive], ps=[
        {**CONFIRMED, **{k: row[k] for k in ("pl_name", "pl_orbper")}} for row in rows[::arrive]])
    assert float(conn.execute("SELECT teff_k FROM star").fetchone()["teff_k"]) == 7205
    for row in rows:
        page = queries.resolve_target(conn, row["pl_name"])
        head = queries.target_head_facts(conn, row["pl_name"])
        assert (page["star"]["teff_k"], head["teff_k"]) == (float(row["st_teff"]),) * 2


@pytest.mark.db
@pytest.mark.parametrize("arrive", [1, -1], ids=["in-order", "reversed"])
def test_of_equal_solutions_the_one_nasa_made_its_default_is_shown(built, arrive):
    rows = [{**CONFIRMED, "pl_rade": "3.1"},
            {**PLANET, "pl_rade": "3.2", "pl_refname": paper("Aaa et al. 2030")},
            {**PLANET, "pl_rade": "3.3", "pl_refname": paper("Zzz et al. 2030")}]
    conn, _ = built(ps=rows[::arrive])
    assert float(conn.execute("SELECT planet_radius_re AS r FROM candidate").fetchone()["r"]) == 3.1


@pytest.mark.db
def test_the_served_table_counts_the_references_behind_the_claims_that_count(built):
    """Kepler-1999 b and TRAPPIST-1 in one: what a crawler reads in the table is what the page
    says, a range of the claims that count and how many references gave them."""
    conn, _ = built(
        ps=[{**CONFIRMED, "pl_rade": "3.29", "st_teff": "2520", "st_refname": DOE},
            {**PLANET, "soltype": "Published Confirmed", "pl_refname": ROE, "pl_rade": "3.31",
             "st_teff": "2566", "st_refname": ROE},
            {**PLANET, "soltype": "Kepler Project Candidate (q1_q17_dr24_koi)",
             "pl_refname": _edition("Q1-Q17 DR24 KOI Table"), "pl_rade": "4282.98"},
            {**PLANET, "soltype": "TESS Project Candidate", "pl_refname": _edition("ExoFOP"),
             "st_refname": _edition("ExoFOP"), "st_teff": "5780"}],
        toi={**TOI, "st_teff": "5780"})
    facts = queries.target_head_facts(conn, "Test-1 b")
    assert {a: facts["ps_references"][a] for a in ("planet_radius_re", "teff_k")} == {
        "planet_radius_re": 2, "teff_k": 2}
    table = entity_head.archive_table(facts)
    said = {row["label"]: dict(zip(table["columns"], row["cells"], strict=True))
            for row in table["rows"]}
    assert said["Planet radius (Earth radii)"]["NASA Archive, per publication"] == (
        "3.29 to 3.31 (2 references, 1 value set aside)")
    assert said["Host Teff (K)"] == {
        "NASA Archive, per publication": "2520 to 2566 (2 references, 1 value set aside)",
        "NASA TOI table": "5780 (TESS default, not measured)"}


@pytest.mark.db
@pytest.mark.parametrize(("others", "alone"), [
    ({}, True),
    ({"toi": {**TOI, "tfopwg_disp": "FP"}}, True),  # another list, but not one that says planet
    ({"toi": {**TOI, "tfopwg_disp": "KP"}}, False),
    ({"ps": {**CONFIRMED, "pl_controv_flag": "1"}}, False),
], ids=["koi-alone", "tess-says-no", "tess-says-yes", "nasa-lists-it"])
def test_a_planet_that_only_the_koi_table_calls_one_says_so(built, others, alone):
    """The KOI table still has Kepler-854 b as CONFIRMED. NASA took it off its list of planets
    after it was found to be a small star."""
    conn, _ = built(cumulative={**KOI, "koi_disposition": "CONFIRMED", "kepler_name": "Test-1 b"},
                    **others)
    assert queries.resolve_target(conn, "K09001.01")["not_in_planet_tables"] is alone
    facts = queries.target_head_facts(conn, "K09001.01")
    said = [b["text"] for b in entity_head.dossier_body(facts)["blocks"] if b["type"] == "p"]
    assert any("Kepler KOI table calls this a confirmed planet" in text for text in said) is alone


@pytest.mark.db
def test_the_same_dip_listed_on_two_stars_is_pointed_out(built):
    """TOI 2183.01 and TOI 1152.01: two TIC numbers on one spot of sky, one signal, and one page
    said candidate while the other said false positive."""
    def toi(number, tid, dec="20", period="4", ra="10"):
        return {"toi": number, "tid": tid, "ra": ra, "dec": dec, "pl_orbper": period,
                "tfopwg_disp": "FP"}

    arcsec = 1 / 3600
    conn, _ = built(toi=[
        {**toi("9001.01", "990000001"), "tfopwg_disp": "PC"},
        toi("9001.02", "990000001", period="4.001"),  # its own star
        toi("9002.01", "990000002", dec=f"{20 + 1.5 * arcsec:.8f}", period="4.007"),
        toi("9003.01", "990000003", dec=f"{20 - 0.5 * arcsec:.8f}"),
        toi("9004.01", "990000004", dec=f"{20 + 1.5 * arcsec:.8f}", period="4.009"),  # 0.22% off
        toi("9005.01", "990000005", dec=f"{20 - 2.5 * arcsec:.8f}"),  # too far
        toi("9006.01", "990000006", ra=f"{10 + 2.5 * arcsec:.8f}")])  # 2.35 arcsec at this height
    same = queries.resolve_target(conn, "9001.01")["same_signal"]
    assert [(s["name"], s["tic_id"], s["disposition"], s["period_days"], s["sep_arcsec"])
            for s in same] == [("TOI 9003.01", "990000003", "FALSE_POSITIVE", 4.0, 0.5),
                               ("TOI 9002.01", "990000002", "FALSE_POSITIVE", 4.007, 1.5)]
    back = queries.resolve_target(conn, "9003.01")["same_signal"]
    assert back[0]["name"] == "TOI 9001.01"
    # a graph built before 0 was read as "not known" holds some, until the next rebuild
    conn.execute("UPDATE candidate SET period_days = 0")
    assert queries.resolve_target(conn, "9001.01")["same_signal"] == []


# ---- how sure a disagreement is --------------------------------------------------------------


def _apart(*claims) -> tuple | None:
    """(sigma, lower value, higher value) of claims given as (value, up, down, reference), where
    more than 10% is too far."""
    found = tension((Claim(Decimal(value), *(m and Decimal(m) for m in (up, down)), ref)
                     for value, up, down, ref in claims), 0.10)
    return found and (found.sigma, float(found.low.value), float(found.high.value))


@pytest.mark.parametrize(("claims", "expected"), [
    # 0.2 apart: with margins of 0.02 seven sigma, with margins of 0.2 less than one
    ([("1.2", "0.02", "0.02", "A"), ("1.4", "0.02", "0.02", "B")], (7.1, 1.2, 1.4)),
    ([("1.2", "0.2", "0.2", "A"), ("1.4", "0.2", "0.2", "B")], (0.7, 1.2, 1.4)),
    # the margins that face each other count: up from the lower, down from the higher
    ([("1.2", "0.03", "9", "A"), ("1.4", "9", "0.04", "B")], (4.0, 1.2, 1.4)),
    # a margin that is given for one side is meant for both
    ([("1.2", None, "0.03", "A"), ("1.4", "0.04", None, "B")], (4.0, 1.2, 1.4)),
    # the lowest and the highest are not the two that fit together least
    ([("1", "2", "2", "A"), ("2", "0.1", "0.1", "B"), ("3", "0.1", "0.1", "C"),
      ("9", "8", "8", "D")], (7.1, 2, 3)),
    # 21.05 and 21.06 are ten sigma apart, and nobody's disagreement
    ([("21.05", "0.0007", "0.0007", "A"), ("21.06", "0.0007", "0.0007", "B"),
      ("24", "2", "2", "C")], (1.5, 21.05, 24)),
    ([("0.9", "0.01", "0.01", "A"), ("1", "0.01", "0.01", "B")], None),
    # nobody disagrees with themselves, or without a margin
    ([("1.2", "0.02", "0.02", "A"), ("1.4", "0.02", "0.02", "A")], None),
    ([("1.2", "0.02", "0.02", "A"), ("1.4", None, None, "B")], None),
    ([("1.2", "0.02", "0.02", "A")], None),
    ([], None),
])
def test_the_two_claims_that_fit_together_least(claims, expected):
    assert _apart(*claims) == expected == _apart(*reversed(claims))


@pytest.mark.db
def test_the_list_and_the_page_say_how_far_apart_the_margins_leave_them(built):
    """In the list, on the page and for an agent. 1.2 and 1.4 with margins of 0.03 and 0.04 are four
    sigma apart; the 2.0 nobody gave a margin is the highest value and in no pair."""
    radius = {"pl_radeerr1": "0.03", "pl_radeerr2": "-0.05"}
    conn, _ = built(
        ps=[{**CONFIRMED, "pl_rade": "1.2", **radius},
            {**PLANET, "pl_rade": "1.4", "pl_radeerr1": "0.05", "pl_radeerr2": "-0.04",
             "pl_refname": ROE}],
        pscomppars={**PLANET, "pl_rade": "1.2", **radius, "pl_rade_reflink": DOE},
        toi={**TOI, "pl_rade": "2"})
    apart = {"sigma": 4.0, "low": {"value": 1.2, "margin": 0.03, "by": "Doe et al. 2027"},
             "high": {"value": 1.4, "margin": 0.04, "by": "Roe et al. 2028"}}
    (row,) = queries.list_conflicts(conn, "radius")["rows"]
    assert (row["min"], row["max"], row["tension"]) == (1.2, 2.0, apart)
    page = queries.resolve_target(conn, "Test-1 b")
    group = next(a for a in page["attributes"] if a["attribute"] == "planet_radius_re")
    assert group["conflict"] and group["tension"] == apart
    assert {(a["source"], a["value"], a["err_plus"], a["err_minus"])
            for a in group["assertions"]} == {
        ("ps", "1.2", 0.03, 0.05), ("ps", "1.4", 0.05, 0.04), ("pscomppars", "1.2", 0.03, 0.05),
        ("nea_toi", "2", None, None)}
    (asked,) = queries.target_conflicts(conn, "Test-1 b")["conflicts"]
    assert asked["tension"] == apart


@pytest.mark.db
def test_what_does_not_count_is_in_no_pair_either(built):
    """A limit, a value the Archive calculated, a superseded table: neither end of the list's range,
    and no evidence that two papers are at odds. Nor does what the site does not compare: papers
    name different transits of a planet, and weigh it by different means."""
    exact = {"pl_radeerr1": "0.01", "pl_radeerr2": "-0.01", "pl_bmasseerr1": "0.1",
             "pl_bmasseerr2": "-0.1", "pl_tranmiderr1": "0.001", "pl_tranmiderr2": "-0.001"}
    conn, _ = built(
        ps=[{**CONFIRMED, "pl_rade": "1.2", "pl_bmasse": "2", "pl_tranmid": "2459000", **exact},
            {**PLANET, "pl_rade": "9", "pl_radelim": "1", "pl_refname": ROE, **exact},
            {**PLANET, "pl_rade": "5", "pl_refname": _edition("Q1-Q12 KOI Table"), **exact}],
        cumulative={**KOI, "koi_prad": "1.7", "koi_prad_err1": "0.3", "koi_prad_err2": "-0.5"},
        pscomppars={**PLANET, "pl_rade": "7", "pl_rade_reflink": CALCULATED, "pl_bmasse": "9",
                    "pl_bmasse_reflink": ROE, "pl_tranmid": "2459004", "pl_tranmid_reflink": ROE,
                    **exact})
    groups = {a["attribute"]: a for a in queries.resolve_target(conn, "Test-1 b")["attributes"]}
    assert groups["planet_radius_re"]["tension"] == {
        "sigma": 1.0, "low": {"value": 1.2, "margin": 0.01, "by": "Doe et al. 2027"},
        "high": {"value": 1.7, "margin": 0.5, "by": "koi"}}
    assert groups["planet_mass_me"]["tension"] is groups["epoch_bjd"]["tension"] is None


# ---- every planet of the real graph ----------------------------------------------------------

_CHECKED = [a for a, spec in queries.ATTRIBUTES.items()
            if spec["kind"] == "disposition" or spec.get("threshold") is not None]


@pytest.mark.graph
@pytest.mark.db
@pytest.mark.parametrize("attribute", _CHECKED)
def test_the_list_and_the_page_agree_on_every_planet(db_conn, attribute):
    """The list and the count decide in SQL, the page and its head in Python. They are compared on
    the claims of every planet, and a page is opened for some of both kinds."""
    db_conn.row_factory = dict_row
    spec = queries.ATTRIBUTES[attribute]
    level = f"{spec['level']}_id"
    verdict = spec["kind"] == "disposition"
    if verdict:
        cte, params = queries._DISPO_CTE, {}
    else:
        cte = queries._numeric_conflict_cte(level)
        params = {"attr": attribute, "numre": queries.NUM_RE, "threshold": spec["threshold"]}
    listed = {r["eid"] for r in db_conn.execute(cte + "SELECT eid FROM conflicted", params)}

    identity = queries._IDENTITY[level]
    aside = (queries.label_set_aside("sa.source", "dm.canonical_disposition", identity["eid"])
             if verdict else queries.number_set_aside())
    claims = defaultdict(list)
    for row in db_conn.execute(
        f"""
        WITH {queries._identity_cte()}
        SELECT {identity['eid']} AS eid, sa.source, sa.source_ref, sa.value, sa.err_plus,
               sa.err_minus, sa.qualifier, dm.canonical_disposition, {aside} AS set_aside
        FROM source_assertion sa
        {identity['join']}
        LEFT JOIN disposition_mapping dm ON sa.attribute = 'disposition'
             AND dm.source = sa.source AND dm.source_value = sa.value
        WHERE sa.attribute = %(attr)s AND sa.{level} IS NOT NULL
        """, {"attr": attribute},
    ):
        claims[row.pop("eid")].append(row)
    flagged = {eid for eid, rows in claims.items()
               if queries._attribute_conflict(attribute, spec, rows)}
    assert flagged == listed

    if not verdict:  # and how far apart the two least compatible claims are
        cte = queries._numeric_conflict_cte(level, with_tension=True)
        for row in db_conn.execute(cte + "SELECT * FROM conflicted", params):
            in_sql = None if row["sigma"] is None else queries._tension(*(row[k] for k in (
                "sigma", "low", "low_margin", "low_ref", "high", "high_margin", "high_ref")))
            in_python = queries._attribute_tension(attribute, spec, claims[row["eid"]])
            assert in_python == in_sql, row["eid"]

    chance = random.Random(attribute)
    for eid in [e for some in (listed, claims.keys() - listed)
                for e in chance.sample(sorted(some), min(4, len(some)))]:
        page = queries.resolve_target(db_conn, eid)
        assert (attribute in page["conflict_attributes"]) is (eid in listed), eid
        head = queries.head_facts_for(db_conn, [eid])[eid]
        assert (attribute in head["conflict_attributes"]) is (eid in listed), eid


# ---- the catalog the site is built with offline ------------------------------------------------


def test_the_method_page_tells_every_threshold():
    """A planet's page marks a transit depth or a star's radius as disagreeing too, and the About
    page explained the thresholds of the four lists alone."""
    # no source gives a parallax
    thresholds = {a: f"{100 * s['threshold']:g}%" for a, s in queries.ATTRIBUTES.items()
                  if s.get("threshold") and a != "parallax_mas"}
    assert thresholds == {
        "planet_radius_re": "10%", "period_days": "1%", "teff_k": "5%", "depth_ppm": "10%",
        "duration_hr": "10%", "rstar_rsun": "10%", "logg": "10%", "tmag": "5%", "vmag": "5%"}
    page = pathlib.Path(__file__).resolve().parents[1] / "web/src/views/About.tsx"
    text = " ".join(html.unescape(page.read_text().replace("&rsquo;", "'")).split())
    for told in ("10% for planet radius, 1% for the orbital period, 5% for host effective temp",
                 "the depth and duration of its transit and the radius and surface gravity (log g) "
                 "of its star, at 10% each, and the star's TESS and V magnitudes, at 5%"):
        assert told in text


def test_the_offline_catalog_flags_what_the_api_would_flag():
    """VITE_API_MOCK=1 reads the API's answers from files. They hold the claims, so the rule can
    say what each page and each list row must show."""
    fixtures = pathlib.Path(__file__).resolve().parents[1] / "web/src/api/fixtures"
    targets = json.loads((fixtures / "targets.json").read_text(encoding="utf-8"))["targets"]
    for t in targets.values():
        name = t["candidate"]["name"]
        for a in t["attributes"]:
            meta = queries.ATTRIBUTES[a["attribute"]]
            flag = queries._attribute_conflict(a["attribute"], meta, a["assertions"])
            assert a["conflict"] == flag, (name, a["attribute"])
            apart = flag and queries._attribute_tension(a["attribute"], meta, a["assertions"])
            assert a["tension"] == (apart or None), (name, a["attribute"])
        fought = [a["attribute"] for a in t["attributes"] if a["conflict"]]
        assert t["conflict_attributes"] == fought, name
    for kind, spec in queries.CONFLICT_TYPES.items():
        page = json.loads((fixtures / f"conflicts_{kind}.json").read_text(encoding="utf-8"))
        shown = [targets[str(r["candidate_id"])] for r in page["rows"]
                 if str(r["candidate_id"]) in targets]
        assert shown, kind
        assert all(spec["attribute"] in t["conflict_attributes"] for t in shown), kind
