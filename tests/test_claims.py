"""What kind of number each claim is, from the Archive's row to the resolved value and the verdict.

The Archive's planet tables mix measurements with three other kinds of number: limits ("less than
this"), minimum masses, and values it calculated itself from another quantity (a radius from the
mass). Printed alike, a guess looks like a measurement and two sources that agree look at odds.
"""

import pytest
from psycopg.rows import dict_row

from api import queries, stories
from identity import assertions, build, resolve
from ingest import loaders
from quality import report
from tests.archive_rows import (
    CALCULATED,
    COLMAPS,
    columns,
    land,
    paper,
    read_by_the_claims,
)

DOE, ROE = paper("Doe et al. 2027"), paper("Roe et al. 2028")


@pytest.mark.parametrize("table", ["ps", "pscomppars"])
def test_every_column_the_loader_reads_is_one_its_query_asks_for(table):
    assert {src for _typed, src, _kind in COLMAPS[table]} <= set(columns(table))


@pytest.mark.parametrize("table", loaders.NEA_QUERIES)
def test_every_flag_citation_and_margin_a_claim_reads_is_one_its_query_asks_for(table):
    """They stay in the raw row (`extra`), so a misspelt one would be NULL and pass for a plain
    value without a word."""
    read, asked = read_by_the_claims(table), set(columns(table))
    assert read and read <= asked
    assert {c for c in read if c[-4:-1] == "err"} == {c for c in asked if c[-4:-1] == "err"}


def _build(conn) -> None:
    build.build(conn)
    assertions.extract(conn)
    resolve.resolve(conn)


def _claims(conn, attribute) -> set[tuple]:
    return {tuple(r) for r in conn.execute(
        "SELECT source, value::float8, qualifier FROM source_assertion WHERE attribute = %s",
        (attribute,))}


PLANET = {"pl_name": "Test-1 b", "hostname": "Test-1", "tic_id": "TIC 990000001",
          "ra": "10", "dec": "20"}


@pytest.mark.db
def test_a_value_the_archive_calculated_is_not_a_measurement(empty_catalog):
    """51 Peg b's radius: the composite works it out from the mass. A paper's own radius for the
    same planet is a measurement and wins, though the composite comes first in the order."""
    land(empty_catalog, "pscomppars", {
        **PLANET, "pl_rade": "13.2", "pl_radelim": "0", "pl_rade_reflink": CALCULATED,
        "pl_bmasse": "150", "pl_bmassprov": "Mass", "pl_bmasse_reflink": DOE,
        "pl_orbper": "4.2", "pl_orbper_reflink": DOE})
    land(empty_catalog, "ps", {**PLANET, "pl_rade": "10.1", "pl_radelim": "0", "pl_refname": DOE})
    _build(empty_catalog)
    assert _claims(empty_catalog, "planet_radius_re") == {
        ("pscomppars", 13.2, "calculated"), ("ps", 10.1, None)}
    radius, mass, period, qualifiers = empty_catalog.execute(
        "SELECT planet_radius_re::float8, planet_mass_me::float8, period_days::float8, qualifiers "
        "FROM candidate").fetchone()
    assert (radius, mass, period) == (10.1, 150, 4.2)
    assert qualifiers == {}


@pytest.mark.db
def test_with_nothing_measured_the_estimate_is_kept_and_says_so(empty_catalog):
    land(empty_catalog, "pscomppars", {
        **PLANET, "pl_rade": "13.2", "pl_rade_reflink": CALCULATED,
        "pl_bmasse": "146", "pl_bmassprov": "Msini", "pl_bmasse_reflink": DOE})
    land(empty_catalog, "ps", {**PLANET, "pl_rade": "20", "pl_radelim": "1", "pl_refname": DOE})
    _build(empty_catalog)
    radius, qualifiers = empty_catalog.execute(
        "SELECT planet_radius_re::float8, qualifiers FROM candidate").fetchone()
    assert radius == 13.2  # an estimate beats a limit, whichever source each came from
    assert qualifiers == {"planet_radius_re": "calculated", "planet_mass_me": "msini"}


@pytest.mark.db
@pytest.mark.parametrize(
    ("in_a_paper", "in_the_composite", "shown"),
    [
        # Kepler-323 b, 1.4 Earth radii: 684 Earth masses in 2014, less than 3.9 by now
        ({"pl_bmasse": "684.4"}, {"pl_bmasse": "3.9", "pl_bmasselim": "1"}, (3.9, "upper_limit")),
        ({"pl_bmasse": "1.1"}, {"pl_bmasse": "8.7", "pl_bmasselim": "1"}, (1.1, None)),
        # a planet of at least 398 Earth masses can have more than 447
        ({"pl_bmasse": "398.2", "pl_bmassprov": "Msini"},
         {"pl_bmasse": "447", "pl_bmasselim": "-1"}, (398.2, "msini")),
        ({"pl_bmasse": "10.2", "pl_bmassprov": "Msini"},
         {"pl_bmasse": "8.2", "pl_bmasselim": "1"}, (8.2, "upper_limit")),
    ],
    ids=["ruled-out", "inside-the-limit", "minimum-under-a-lower-limit", "minimum-over-the-limit"],
)
def test_a_value_the_composites_limit_rules_out_is_not_shown_first(
        empty_catalog, in_a_paper, in_the_composite, shown):
    mass = {"pl_bmassprov": "Mass", "pl_bmasselim": "0", "pl_bmasse_reflink": DOE}
    land(empty_catalog, "ps", {
        **PLANET, "pl_bmassprov": "Mass", "pl_bmasselim": "0", "pl_refname": ROE, **in_a_paper})
    land(empty_catalog, "pscomppars", {**PLANET, **mass, **in_the_composite})
    _build(empty_catalog)
    value, kind = empty_catalog.execute(
        "SELECT planet_mass_me::float8, qualifiers->>'planet_mass_me' FROM candidate").fetchone()
    assert (value, kind) == shown


@pytest.mark.db
def test_a_radius_from_the_tess_list_gives_way_to_the_composites_lower_limit(empty_catalog):
    """TOI-3807 b: 10.1 Earth radii in the TESS list, more than 18.5 in the paper that NASA's
    composite table quotes."""
    land(empty_catalog, "toi", {"toi": "9001.01", "tid": "990000001", "tfopwg_disp": "CP",
                                "pl_orbper": "2.9", "pl_rade": "10.0928"})
    land(empty_catalog, "pscomppars", {
        **PLANET, "pl_orbper": "2.9", "pl_orbper_reflink": DOE,
        "pl_rade": "18.49", "pl_radelim": "-1", "pl_rade_reflink": DOE})
    land(empty_catalog, "ps", {
        **PLANET, "pl_orbper": "2.9", "pl_rade": "8.5", "pl_radelim": "0", "pl_refname": ROE})
    _build(empty_catalog)
    assert empty_catalog.execute(
        "SELECT planet_radius_re::float8, qualifiers FROM candidate "
        "WHERE canonical_name = 'Test-1 b'").fetchone() == (
            18.49, {"planet_radius_re": "lower_limit"})
    # in the list of radii the range is of the two that were measured, and the limit says it is one
    empty_catalog.row_factory = dict_row
    (row,) = queries.list_conflicts(empty_catalog, "radius")["rows"]
    assert [row[k] for k in ("resolved_value", "resolved_qualifier", "min", "max")] == [
        18.49, "lower_limit", 8.5, 10.0928]


@pytest.mark.db
@pytest.mark.parametrize(
    ("row", "qualifier"),
    [
        ({"pl_bmassprov": "Mass"}, None),
        ({"pl_bmassprov": "Msin(i)/sin(i)"}, None),  # corrected for the tilt: a true mass
        ({"pl_bmassprov": "Msini"}, "msini"),
        ({"pl_bmassprov": "M-R relationship"}, "calculated"),
        ({"pl_bmassprov": "Mass", "pl_bmasselim": "1"}, "upper_limit"),
        ({"pl_bmassprov": "Msini", "pl_bmasselim": "-1"}, "lower_limit"),
        ({}, None),
    ],
    ids=["mass", "msini-over-sini", "msini", "from-radius", "upper", "lower", "no-provenance"],
)
def test_what_the_archive_says_of_a_mass(empty_catalog, row, qualifier):
    land(empty_catalog, "pscomppars", {**PLANET, "pl_bmasse": "5", "pl_bmasselim": "0", **row})
    _build(empty_catalog)
    assert _claims(empty_catalog, "planet_mass_me") == {("pscomppars", 5.0, qualifier)}


def _margins_of(conn, source) -> dict[str, tuple]:
    """{attribute: (how much larger, how much smaller)} of what one source says."""
    return {a: (up, down) for a, up, down in conn.execute(
        "SELECT attribute, err_plus::float8, err_minus::float8 FROM source_assertion "
        "WHERE source = %s AND attribute <> 'disposition'", (source,))}


@pytest.mark.db
def test_a_value_brings_its_margin(empty_catalog):
    """The Archive gives how much larger a value can be, and how much smaller as a negative number.
    A 0 is a cell that had to be filled: no radius is known exactly."""
    land(empty_catalog, "ps", {
        **PLANET, "pl_refname": DOE, "st_refname": DOE,
        "pl_rade": "1.25", "pl_radeerr1": "0.11", "pl_radeerr2": "-0.09",
        "pl_trandep": "0.5", "pl_trandeperr1": "0.02", "pl_trandeperr2": "-0.03",  # in percent
        "pl_orbper": "4", "pl_orbpererr1": "0", "pl_orbpererr2": "0",
        "pl_bmasse": "3.9", "pl_bmasselim": "1",
        "st_teff": "5000", "st_tefferr1": "1e+02"})
    land(empty_catalog, "cumulative", {
        "kepid": "9900001", "kepoi_name": "K09001.01", "ra": "10", "dec": "20", "koi_prad": "2",
        "koi_prad_err1": "0.3", "koi_prad_err2": "-0.2", "koi_steff": "5100",
        "koi_steff_err1": "150", "koi_steff_err2": "-170"})
    land(empty_catalog, "toi", {
        "toi": "9001.01", "tid": "990000009", "ra": "50", "dec": "20", "pl_trandurh": "3",
        "pl_trandurherr1": "0.4", "pl_trandurherr2": "-0.4"})
    _build(empty_catalog)
    assert _margins_of(empty_catalog, "ps") == {
        "planet_radius_re": (0.11, 0.09), "depth_ppm": (200, 300), "period_days": (None, None),
        "planet_mass_me": (None, None), "teff_k": (100, None)}
    assert _margins_of(empty_catalog, "koi") == {
        "planet_radius_re": (0.3, 0.2), "teff_k": (150, 170)}
    assert _margins_of(empty_catalog, "nea_toi") == {"duration_hr": (0.4, 0.4)}


@pytest.mark.db
@pytest.mark.parametrize("word", ["err", "Error"])
def test_exofop_s_one_margin_goes_both_ways(empty_catalog, word):
    """Its two lists spell the header differently, and either may change."""
    land(empty_catalog, "exofop_toi", {
        "TOI": "9001.01", "TIC ID": "990000001", "Period (days)": "4.5",
        f"Period (days) {word}": "0.001", "Stellar Eff Temp (K)": "5000",
        f"Stellar Eff Temp (K) {word}": "120", "Depth (ppm)": "900",
        f"Depth (ppm) {word}": "not given"})
    land(empty_catalog, "exofop_ctoi", {
        "CTOI": "990000002.01", "TIC ID": "990000002", "Planet Radius (R_Earth)": "2",
        f"Planet Radius (R_Earth) {word}": "0.25"})
    _build(empty_catalog)
    assert _margins_of(empty_catalog, "exofop_toi") == {
        "period_days": (0.001, 0.001), "teff_k": (120, 120), "depth_ppm": (None, None)}
    assert _margins_of(empty_catalog, "exofop_ctoi") == {"planet_radius_re": (0.25, 0.25)}


@pytest.mark.db
def test_a_limit_is_marked_whatever_it_limits(empty_catalog):
    limits = {"pl_orbper": "pl_orbperlim", "pl_rade": "pl_radelim", "pl_orbsmax": "pl_orbsmaxlim",
              "pl_trandep": "pl_trandeplim", "pl_trandur": "pl_trandurlim",
              "st_teff": "st_tefflim", "st_logg": "st_logglim", "st_rad": "st_radlim",
              "st_mass": "st_masslim"}
    row = {**PLANET, **dict.fromkeys(limits, "2"), **dict.fromkeys(limits.values(), "-1")}
    land(empty_catalog, "ps", row)
    land(empty_catalog, "pscomppars", row)
    _build(empty_catalog)
    got = empty_catalog.execute(
        "SELECT DISTINCT attribute, qualifier FROM source_assertion "
        "WHERE attribute <> 'disposition' ORDER BY 1").fetchall()
    assert got == [(a, "lower_limit") for a in (
        "depth_ppm", "duration_hr", "logg", "mstar_msun", "period_days", "planet_radius_re",
        "rstar_rsun", "semi_major_axis_au", "teff_k")]


@pytest.mark.db
def test_the_composite_cites_the_paper_each_value_came_from(empty_catalog):
    land(empty_catalog, "pscomppars", {
        **PLANET, "pl_orbper": "4.2", "pl_orbper_reflink": DOE, "st_teff": "5000",
        "st_teff_reflink": ROE, "sy_dist": "50"})
    _build(empty_catalog)
    refs = dict(empty_catalog.execute(
        "SELECT attribute, source_ref FROM source_assertion WHERE attribute <> 'disposition'"))
    assert refs == {"period_days": DOE, "teff_k": ROE, "distance_pc": None}


@pytest.mark.db
def test_a_claim_carries_its_citation_and_the_papers_address(empty_catalog):
    """The page links each value to its paper. NASA's word for a value it worked out itself comes
    with a link inside its own site, which is not an address to send anybody to."""
    land(empty_catalog, "pscomppars", {
        **PLANET, "pl_rade": "13.2", "pl_rade_reflink": CALCULATED,
        "pl_orbper": "4.2", "pl_orbper_reflink": DOE})
    _build(empty_catalog)
    empty_catalog.row_factory = dict_row
    target = queries.resolve_target(empty_catalog, "Test-1 b")
    cited = {a["attribute"]: [(c["source_ref"], c["source_url"]) for c in a["assertions"]]
             for a in target["attributes"]}
    assert cited == {
        "disposition": [(None, None)],
        "period_days": [("Doe et al. 2027", "https://ui.adsabs.harvard.edu/abs/x")],
        "planet_radius_re": [("Calculated Value", None)],
    }


@pytest.mark.db
def test_a_host_without_a_tic_number_keeps_its_star_values(empty_catalog):
    """Joined by TIC alone, all 299 such hosts (nearly every microlensing host) had no
    temperature, mass or distance."""
    row = {**PLANET, "tic_id": "", "st_mass": "0.3", "st_teff": "3400", "sy_dist": "7000"}
    land(empty_catalog, "pscomppars", row)
    land(empty_catalog, "ps", {**row, "discoverymethod": "Microlensing", "sy_dist": "6500",
                               "sy_refname": ROE, "pl_refname": DOE})
    _build(empty_catalog)
    assert empty_catalog.execute(
        "SELECT canonical_name, tic_id, teff_k::float8, mstar_msun::float8, distance_pc::float8 "
        "FROM star").fetchall() == [("Test-1", None, 3400, 0.3, 7000)]
    # a microlensing distance is part of each paper's solution, so the paper's is a claim too
    assert _claims(empty_catalog, "distance_pc") == {("pscomppars", 7000, None), ("ps", 6500, None)}


@pytest.mark.db
def test_a_transit_papers_row_does_not_repeat_the_systems_distance(empty_catalog):
    land(empty_catalog, "pscomppars", {**PLANET, "sy_dist": "50"})
    land(empty_catalog, "ps", {**PLANET, "sy_dist": "50", "discoverymethod": "Transit"})
    _build(empty_catalog)
    assert _claims(empty_catalog, "distance_pc") == {("pscomppars", 50, None)}


@pytest.mark.db
def test_a_snapshot_from_before_the_flags_still_builds(empty_catalog):
    """The first rebuild after a deploy reads rows the old loader landed: no flags, no
    citations, none of the new columns."""
    run = empty_catalog.execute(
        "INSERT INTO ingest_run (source, endpoint, started_at, status) "
        "VALUES ('nea', 'tap_pscomppars', now(), 'ok') RETURNING ingest_run_id").fetchone()[0]
    empty_catalog.execute(
        "INSERT INTO raw_pscomppars (pl_name, hostname, tic_id, period_days, planet_radius_re, "
        "disc_facility, extra, ingest_run_id) VALUES ('Test-1 b', 'Test-1', 990000001, 4.2, 13.2, "
        "'Kepler', '{}', %s)", (run,))
    _build(empty_catalog)
    assert empty_catalog.execute(
        "SELECT period_days::float8, planet_radius_re::float8, disc_facility, disc_year, "
        "discovery_method, qualifiers FROM candidate"
    ).fetchall() == [(4.2, 13.2, "Kepler", None, None, {})]


# ---- a claim that is not a measurement never counts as a disagreement ------------------------


def _item(source, value, qualifier=None, paper=None):
    return {"source": source, "value": value, "qualifier": qualifier, "source_ref": paper}


def test_only_measurements_can_disagree():
    meta = queries.ATTRIBUTES["planet_radius_re"]

    def disagree(*items):
        return queries._attribute_conflict("planet_radius_re", meta, list(items))

    assert disagree(_item("ps", "10"), _item("koi", "20"))
    for qualifier in ("calculated", "upper_limit", "lower_limit"):
        assert not disagree(_item("ps", "10"), _item("pscomppars", "20", qualifier))
    # ... and the measurements still do beside one
    assert disagree(_item("ps", "10"), _item("koi", "20"), _item("pscomppars", "15", "calculated"))


def test_one_paper_does_not_disagree_with_itself():
    """ps holds each solution a paper gives, and the composite table picks one of them."""
    meta = queries.ATTRIBUTES["period_days"]
    solutions = [_item("ps", "3140", paper="Han"), _item("ps", "5480", paper="Han"),
                 _item("pscomppars", "5480", paper="Han")]
    assert not queries._attribute_conflict("period_days", meta, solutions)
    for other in (_item("ps", "3140", paper="Ryu"), _item("nea_toi", "5480")):
        assert queries._attribute_conflict("period_days", meta, [*solutions, other])
    # a limit from another paper is no second opinion
    assert not queries._attribute_conflict(
        "period_days", meta, [*solutions, _item("ps", "100", "lower_limit", paper="Ryu")])


@pytest.mark.db
def test_the_list_the_dossier_and_the_report_agree_on_what_is_a_disagreement(empty_catalog):
    guess, real = dict(PLANET), {**PLANET, "pl_name": "Test-2 b", "hostname": "Test-2",
                                 "tic_id": "TIC 990000002"}
    land(empty_catalog, "pscomppars",
         {**guess, "pl_rade": "13.2", "pl_rade_reflink": CALCULATED},
         {**real, "pl_rade": "13.2", "pl_rade_reflink": DOE})
    land(empty_catalog, "ps", {**guess, "pl_rade": "10", "pl_refname": DOE},
         {**real, "pl_rade": "10", "pl_refname": ROE})
    _build(empty_catalog)
    empty_catalog.row_factory = dict_row
    with empty_catalog.cursor() as cur:
        reported = report._numeric_conflicts(cur, "planet_radius_re")
    assert [(r["name"], r["detail"]) for r in reported] == [
        ("Test-2 b", "ps: 10; pscomppars: 13.2")]
    listed = queries.list_conflicts(empty_catalog, "radius", 10, 0)
    assert [r["target"] for r in listed["rows"]] == ["Test-2 b"] and listed["total"] == 1
    assert queries.resolve_target(empty_catalog, "Test-1 b")["conflict_attributes"] == []
    assert queries.resolve_target(empty_catalog, "Test-2 b")["conflict_attributes"] == [
        "planet_radius_re"]


@pytest.mark.db
def test_masses_and_distances_are_shown_and_not_flagged(empty_catalog):
    """A microlensing planet often has several published solutions that lie far apart."""
    row = {**PLANET, "tic_id": "", "discoverymethod": "Microlensing", "pl_bmassprov": "Mass"}
    land(empty_catalog, "ps", {**row, "pl_bmasse": "3", "sy_dist": "4000", "pl_refname": DOE},
         {**row, "pl_bmasse": "9", "sy_dist": "7000", "pl_refname": ROE})
    land(empty_catalog, "pscomppars", {**row, "pl_bmasse": "9", "sy_dist": "7000"})
    _build(empty_catalog)
    empty_catalog.row_factory = dict_row
    target = queries.resolve_target(empty_catalog, "Test-1 b")
    assert target["conflict_attributes"] == []
    mass = next(a for a in target["attributes"] if a["attribute"] == "planet_mass_me")
    assert {a["value"] for a in mass["assertions"]} == {"3", "9"}


@pytest.mark.db
def test_the_landing_sizes_only_the_planets_somebody_measured(empty_catalog):
    """The size chart and the "smallest" record drew the Archive's estimates as measurements."""
    old = {"pl_name": "Old-1 b", "hostname": "Old-1"}
    first = land(empty_catalog, "pscomppars", old)
    empty_catalog.execute("UPDATE ingest_run SET finished_at = '2026-12-01T07:10Z'")
    second = land(
        empty_catalog, "pscomppars", old,
        {"pl_name": "New-1 b", "hostname": "New-1", "pl_rade": "2.4", "pl_rade_reflink": DOE},
        {"pl_name": "New-2 b", "hostname": "New-2", "pl_rade": "0.4",
         "pl_rade_reflink": CALCULATED},
        {"pl_name": "New-3 b", "hostname": "New-3", "pl_rade": "9", "pl_radelim": "1",
         "pl_rade_reflink": DOE},
        {"pl_name": "New-4 b", "hostname": "New-4"})
    with empty_catalog.cursor(row_factory=dict_row) as cur:
        out = stories._confirmed(cur, [{"run": first, "date": "2026-12-01"},
                                       {"run": second, "date": "2026-12-22"}])
    assert {b["bin"]: b["count"] for b in out["sizes"] if b["count"]} == {
        "Sub-Neptune": 1, stories.NO_RADIUS: 3}
    assert out["records"]["smallest"]["pl_name"] == "New-1 b"
    assert {r["pl_name"]: (r["radius_re"], r["radius_qualifier"]) for r in out["newest"]} == {
        "New-1 b": (2.4, None), "New-2 b": (0.4, "calculated"), "New-3 b": (9.0, "upper_limit"),
        "New-4 b": (None, None)}


@pytest.mark.db
def test_a_year_that_is_only_a_limit_holds_no_record_on_the_landing_page(empty_catalog):
    """GJ 508.2 b has been followed for part of one orbit: the Archive's 5,300 days is the least
    its year can be, and the "longest year" tile took such a floor for the length of the year."""
    old = {"pl_name": "Old-1 b", "hostname": "Old-1"}
    first = land(empty_catalog, "pscomppars", old)
    second = land(
        empty_catalog, "pscomppars", old,
        {"pl_name": "New-1 b", "hostname": "New-1", "pl_orbper": "3.5", "pl_orbperlim": "0"},
        {"pl_name": "New-2 b", "hostname": "New-2", "pl_orbper": "400", "pl_orbperlim": "0"},
        {"pl_name": "New-3 b", "hostname": "New-3", "pl_orbper": "5300", "pl_orbperlim": "-1"},
        {"pl_name": "New-4 b", "hostname": "New-4", "pl_orbper": "0.2", "pl_orbperlim": "1"})
    with empty_catalog.cursor(row_factory=dict_row) as cur:
        out = stories._confirmed(cur, [{"run": first, "date": "2026-12-01"},
                                       {"run": second, "date": "2026-12-22"}])
    records = out["records"]
    assert (records["shortest_period"]["pl_name"], records["longest_period"]["pl_name"]) == (
        "New-1 b", "New-2 b")
    assert {r["pl_name"]: (r["period_days"], r["period_qualifier"]) for r in out["newest"]} == {
        "New-1 b": (3.5, None), "New-2 b": (400.0, None), "New-3 b": (5300.0, "lower_limit"),
        "New-4 b": (0.2, "upper_limit")}


def test_the_koi_table_and_the_candidate_lists_carry_no_flags():
    """They publish measurements only, so their queries ask for none."""
    for source in ("exofop_toi", "nea_toi", "exofop_ctoi", "koi"):
        for spec in (*assertions._CANDIDATE_ATTRS[source], *assertions._STAR_ATTRS.get(source, ())):
            assert spec[4] == "NULL"
    assert "lim" not in loaders.NEA_QUERIES["cumulative"]
