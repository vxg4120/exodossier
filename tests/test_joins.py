"""Which catalog entries are one planet: NASA's own filing first, then the period.

The rows are cut from real ones (their stars and numbers moved out of the way). A wrong join shows a
false positive's claims on a confirmed planet's page; a missed one lists a planet twice.
"""

import pytest

from identity import assertions, build, resolve
from pipeline import select_targets
from tests.archive_rows import land

HOST = {"hostname": "Test-1", "tic_id": "TIC 990000001", "ra": "10", "dec": "20"}
TOI = {"tid": "990000001", "ra": "10", "dec": "20"}
KOI = {"kepid": "9900001", "ra": "10", "dec": "20"}


def _planet(letter, period, *copies, **values):
    """ps rows of one planet: NASA's default solution, and a copy of each (label, period, epoch)
    that it files under the planet."""
    name = {**HOST, "pl_name": f"Test-1 {letter}"}
    return [{**name, "default_flag": "1", "soltype": "Published Confirmed", "pl_orbper": period,
             "pl_tranmid": "2459000.5", **values}] + [
        {**name, "default_flag": "0", "soltype": label, "pl_orbper": copied, "pl_tranmid": epoch}
        for label, copied, epoch in copies]


TESS, KEPLER = "TESS Project Candidate", "Kepler Project Candidate (q1_q17_dr25_koi)"


def _build(conn) -> dict:
    stats = build.build(conn)
    assertions.extract(conn)
    resolve.resolve(conn)
    return stats


def _records(conn) -> dict[str, set]:
    """{record name: its designations}"""
    rows = conn.execute(
        "SELECT c.canonical_name, ei.id_type || ' ' || ei.id_value FROM candidate c "
        "JOIN entity_identifier ei USING (candidate_id)").fetchall()
    records: dict[str, set] = {}
    for name, designation in rows:
        records.setdefault(name, set()).add(designation)
    return records


def _joined_by(conn, designation) -> tuple:
    return conn.execute(
        "SELECT rule_fired, score::float8, ei.confidence::float8 FROM merge_log m "
        "JOIN entity_identifier ei ON ei.candidate_id = m.surviving_id "
        "     AND ei.id_type = m.details->>'id_type' AND ei.id_value = m.details->>'id_value' "
        "WHERE m.entity_type = 'candidate' AND ei.id_value = %s", (designation,)).fetchone()


@pytest.mark.db
def test_a_toi_at_a_multiple_of_the_period_joins_the_planet_nasa_files_it_under(empty_catalog):
    """TOI-2010 b orbits in 141.8 days; TESS caught two transits 1,134.7 days apart and lists that.
    Unjoined, the planet had two pages: one without TESS, one without a name."""
    land(empty_catalog, "ps", *_planet("b", "141.834025", (TESS, "1134.6723963", "2458712.3")))
    land(empty_catalog, "toi", {**TOI, "toi": "9001.01", "pl_orbper": "1134.6723963",
                                "pl_tranmid": "2458712.3", "tfopwg_disp": "CP"})
    _build(empty_catalog)
    assert _records(empty_catalog) == {"Test-1 b": {"name Test-1 b", "toi 9001.01"}}
    assert _joined_by(empty_catalog, "9001.01") == ("archive_filing", 1.0, 0.99)


@pytest.mark.db
def test_a_toi_without_a_period_joins_by_its_epoch(empty_catalog):
    """HD 114082 b: one transit seen, so no period to match; ps copies the epoch."""
    land(empty_catalog, "ps", *_planet("b", "109.75", (TESS, "", "2458712.3")),
         *_planet("c", "300", (TESS, "", "2458800.1")))
    land(empty_catalog, "toi", {**TOI, "toi": "9001.01", "pl_tranmid": "2458800.1"},
         {**TOI, "toi": "9001.02", "pl_tranmid": "2458900.7"})
    _build(empty_catalog)
    assert _records(empty_catalog) == {
        "Test-1 b": {"name Test-1 b"}, "Test-1 c": {"name Test-1 c", "toi 9001.01"},
        "TOI 9001.02": {"toi 9001.02"}}  # an unknown period proves nothing by itself
    assert _joined_by(empty_catalog, "9001.01") == ("archive_filing_epoch", 1.0, 0.95)


@pytest.mark.db
@pytest.mark.parametrize(
    "of", [{"pl_orbper": "4.0000004", "pl_tranmid": "2458712.3001"},  # nearly the same solution
           {"pl_orbper": "4.1", "pl_tranmid": "2458712.3"},
           {"tid": "990000002", "pl_orbper": "4", "pl_tranmid": "2458712.3"}],  # another star
    ids=["another-epoch", "another-period", "another-star"])
def test_what_is_not_a_copy_is_not_nasas_filing(empty_catalog, of):
    """K00932.01 catches the light of its neighbour Kepler-731: nearly the same period and epoch,
    and NASA lists it apart."""
    land(empty_catalog, "ps", *_planet("b", "141.8", (TESS, "4", "2458712.3")))
    land(empty_catalog, "toi", {**TOI, "toi": "9001.01", **of})
    _build(empty_catalog)
    assert set(_records(empty_catalog)) == {"Test-1 b", "TOI 9001.01"}


@pytest.mark.db
def test_a_koi_joins_by_its_filing_or_by_the_name_the_koi_table_gives_it(empty_catalog):
    land(empty_catalog, "ps", *_planet("b", "282.5", (KEPLER, "141.26", "2454967.45")),
         *_planet("c", "20"))
    land(empty_catalog, "cumulative",
         {**KOI, "kepoi_name": "K09001.01", "koi_period": "141.26", "koi_time0bk": "134.45"},
         {**KOI, "kepoi_name": "K09001.02", "koi_period": "60", "kepler_name": "Test-1 c"})
    _build(empty_catalog)
    assert _records(empty_catalog) == {
        "Test-1 b": {"name Test-1 b", "koi K09001.01"},
        "Test-1 c": {"name Test-1 c", "koi K09001.02"}}
    assert _joined_by(empty_catalog, "K09001.01") == ("archive_filing", 1.0, 0.99)
    assert _joined_by(empty_catalog, "K09001.02") == ("kepler_name", 1.0, 1.0)
    assert _joined_by(empty_catalog, "Test-1 c") == ("candidate_seed", 1.0, 1.0)


@pytest.mark.db
@pytest.mark.parametrize(
    ("table", "star", "number", "period", "names"),
    [("cumulative", KOI, "kepoi_name", "koi_period", ("K09001.01", "K09001.03")),
     ("toi", TOI, "toi", "pl_orbper", ("9001.01", "9001.03"))],
    ids=["koi", "toi"])
def test_two_numbers_of_one_catalog_are_two_signals(empty_catalog, table, star, number, period,
                                                    names):
    """Kepler-404 b is K02768.01. K02768.03, a false positive 0.02% away in period, was joined to
    it, and the planet's page called a confirmed planet a false positive."""
    land(empty_catalog, "ps", *_planet("b", "11.829851"))
    land(empty_catalog, table, {**star, number: names[0], period: "11.829856"},
         {**star, number: names[1], period: "11.83271013"})
    _build(empty_catalog)
    records = _records(empty_catalog)
    assert len(records) == 2
    assert any(names[0] in d for d in records["Test-1 b"])
    assert not any(names[1] in d for d in records["Test-1 b"])
    refused = empty_catalog.execute(
        "SELECT c.canonical_name, m.details->>'competing_seed_designations' FROM merge_log m "
        "JOIN candidate c ON c.candidate_id = m.surviving_id "
        "WHERE rule_fired = 'one_per_catalog'").fetchall()
    assert len(refused) == 1 and names[1] in refused[0][0]
    assert refused[0][1] == '["name:Test-1 b"]'


@pytest.mark.db
def test_a_host_that_moved_out_of_reach_is_found_through_its_planets(empty_catalog):
    """Kepler-444 moved 9.9 arcsec between Kepler's catalog and today's: its five planets were
    listed twice, on two stars. Its KIC number belongs to the planets' star."""
    land(empty_catalog, "ps", *_planet("b", "3.6", (KEPLER, "3.6", "2454967.45")))
    far = {**KOI, "dec": "20.00275"}
    land(empty_catalog, "cumulative",
         {**far, "kepoi_name": "K09001.01", "koi_period": "3.6", "koi_time0bk": "134.45"},
         {**far, "kepoi_name": "K09001.02", "koi_period": "7.1", "koi_time0bk": "135"},
         {**far, "kepid": "9900002", "kepoi_name": "K09002.01", "koi_period": "9"})
    stats = _build(empty_catalog)
    assert (stats["koi_coord_matched"], stats["koi_filed"], stats["koi_new_stars"]) == (0, 1, 1)
    assert empty_catalog.execute(
        "SELECT s.canonical_name, count(*) FROM star s JOIN candidate USING (star_id) "
        "GROUP BY 1 ORDER BY 1").fetchall() == [("KIC 9900002", 1), ("Test-1", 2)]
    assert empty_catalog.execute(
        "SELECT s.canonical_name, ei.confidence::float8 FROM entity_identifier ei "
        "JOIN star s USING (star_id) WHERE ei.id_type = 'kic' AND ei.id_value = '9900001'"
    ).fetchall() == [("Test-1", 0.99)]


@pytest.mark.db
@pytest.mark.parametrize("others", [1, 0])
def test_a_toi_follows_its_planet_to_the_companion_star(empty_catalog, others):
    """TOI 2267.02 is listed on the primary's TIC number and filed under a planet of the companion,
    a star NASA has no TIC number for. The primary's number must still lead somewhere: when the TOI
    is all it has, the TOI stays."""
    companion = {"hostname": "Test-1 B", "tic_id": ""}
    land(empty_catalog, "ps", *(
        {**row, **companion} for row in _planet("d", "2.03", (TESS, "2.0344366", "2458712.3"))))
    land(empty_catalog, "toi",
         {**TOI, "toi": "9001.02", "pl_orbper": "2.0344366", "pl_tranmid": "2458712.3"},
         *[{**TOI, "toi": "9001.01", "pl_orbper": "3.5"}] * others)
    _build(empty_catalog)
    stars = dict(empty_catalog.execute(
        "SELECT s.canonical_name, array_agg(c.canonical_name ORDER BY 1) FROM star s "
        "LEFT JOIN candidate c USING (star_id) GROUP BY s.star_id").fetchall())
    if others:
        assert stars == {"TIC 990000001": ["TOI 9001.01"], "Test-1 B": ["Test-1 d"]}
        assert "toi 9001.02" in _records(empty_catalog)["Test-1 d"]
    else:
        assert stars == {"TIC 990000001": ["TOI 9001.02"], "Test-1 B": ["Test-1 d"]}


@pytest.mark.db
def test_a_period_of_zero_is_an_unknown_period(empty_catalog):
    """ExoFOP writes 0 for a period nobody knows. Read as a number it won over the other list's
    real period, and the dossier printed a planet that goes round in 0 days."""
    exofop = {"TIC ID": "990000001"}
    land(empty_catalog, "exofop_toi", {**exofop, "TOI": "9001.01", "Period (days)": "0"},
         {**exofop, "TOI": "9001.02", "Period (days)": "0"})
    land(empty_catalog, "toi", {**TOI, "toi": "9001.01", "pl_orbper": "4.2"},
         {**TOI, "toi": "9001.02", "pl_orbper": "0"})
    land(empty_catalog, "exofop_ctoi",
         {"CTOI": "990000001.01", "TIC ID": "990000001", "Period (days)": "4.21"},
         {"CTOI": "990000001.02", "TIC ID": "990000001", "Period (days)": "0"})
    _build(empty_catalog)
    assert _records(empty_catalog) == {
        "TOI 9001.01": {"toi 9001.01", "ctoi 990000001.01"},
        "TOI 9001.02": {"toi 9001.02"}, "CTOI 990000001.02": {"ctoi 990000001.02"}}
    assert dict(empty_catalog.execute(
        "SELECT canonical_name, period_days::float8 FROM candidate")) == {
        "TOI 9001.01": 4.2, "TOI 9001.02": None, "CTOI 990000001.02": None}
    assert empty_catalog.execute(
        "SELECT count(*) FROM source_assertion WHERE attribute = 'period_days' "
        "AND value::numeric = 0").fetchone() == (0,)


@pytest.mark.db
def test_a_single_transit_is_selected_for_the_light_curve_check_without_a_period(empty_catalog):
    """The answer key of the light-curve check took the 0 for a period, and its page printed it."""
    row = {"TFOPWG Disposition": "PC", "Epoch (BJD)": "2459000.5", "TESS Mag": "9"}
    land(empty_catalog, "exofop_toi",
         {**row, "TIC ID": "990000001", "TOI": "9001.01", "Period (days)": "0"},
         {**row, "TIC ID": "990000002", "TOI": "9002.01", "Period (days)": "45"})
    _build(empty_catalog)
    picked = select_targets.select_targets(empty_catalog)
    assert [(r["toi"], r["stratum"], r["period_days"]) for r in picked] == [
        ("9001.01", "single_transit", None), ("9002.01", "long_period", 45)]


@pytest.mark.db
def test_a_refused_join_is_logged_and_the_rebuild_goes_on(empty_catalog):
    """The log took the period as a Decimal, which is not JSON: the first TOI like the third here
    would have stopped every nightly rebuild from then on."""
    land(empty_catalog, "toi", *({**TOI, "toi": f"9001.0{i}", "pl_orbper": period}
                                 for i, period in enumerate(("10.00", "10.15", "10.07"), start=1)))
    land(empty_catalog, "exofop_ctoi",
         {"CTOI": "990000001.01", "TIC ID": "990000001", "Period (days)": "10.08"})
    _build(empty_catalog)
    assert len(_records(empty_catalog)) == 4
    refused = empty_catalog.execute(
        "SELECT m.rule_fired, c.canonical_name, m.details FROM merge_log m "
        "JOIN candidate c ON c.candidate_id = m.surviving_id "
        "WHERE m.entity_type = 'candidate' AND m.score IS NULL ORDER BY 1").fetchall()
    assert refused == [
        ("one_per_catalog", "TOI 9001.03", {
            "designation": "toi:9001.03", "period_days": 10.07,
            "competing_seed_designations": ["toi:9001.01", "toi:9001.02"]}),
        ("period_ambiguous", "CTOI 990000001.01", {
            "designation": "ctoi:990000001.01", "period_days": 10.08,
            "competing_seed_designations": ["toi:9001.01", "toi:9001.02", "toi:9001.03"]})]


@pytest.mark.db
def test_a_join_by_period_says_how_near_the_periods_are(empty_catalog):
    """Every link of a candidate was logged as certain (score 1.000, confidence 1.00)."""
    land(empty_catalog, "ps", *_planet("b", "10"), *_planet("c", "30"))
    land(empty_catalog, "toi", {**TOI, "toi": "9001.01", "pl_orbper": "10.001"},
         {**TOI, "toi": "9001.02", "pl_orbper": "30.27"})
    _build(empty_catalog)
    assert _joined_by(empty_catalog, "9001.01") == ("period_match<1pct", 0.99, 0.99)
    assert _joined_by(empty_catalog, "9001.02") == ("period_match<1pct", 0.108, 0.80)


@pytest.mark.graph
@pytest.mark.db
@pytest.mark.parametrize(("what", "broken"), [
    ("a record with two TOI or two KOI numbers",
     "SELECT candidate_id FROM entity_identifier WHERE id_type IN ('toi', 'koi') "
     "AND candidate_id IS NOT NULL GROUP BY candidate_id, id_type "
     "HAVING count(DISTINCT id_value) > 1"),
    ("a designation that leads to two records",
     "SELECT id_value FROM entity_identifier WHERE candidate_id IS NOT NULL "
     "GROUP BY id_type, id_value HAVING count(DISTINCT candidate_id) > 1"),
    ("a star without a planet",
     "SELECT star_id FROM star s WHERE NOT EXISTS "
     "(SELECT 1 FROM candidate c WHERE c.star_id = s.star_id)"),
])
def test_the_real_graph_has_no(db_conn, what, broken):
    assert db_conn.execute(broken).fetchall() == [], what
