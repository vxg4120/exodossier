"""What Roman has imaged and what it finds, from the landing tables to every page that shows it:
the end of the nightly rebuild, api/roman.py, the dossier, the page heads and the sitemap."""

import datetime as dt
import warnings

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from api import queries, roman  # noqa: E402
from api.entity_head import compose, dossier_body  # noqa: E402
from api.seo import load_routes, match  # noqa: E402
from scripts.build_graph import run_pipeline  # noqa: E402
from tests.archive_rows import CALCULATED, land, paper  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")

ORIGIN = load_routes()["site"]["origin"]
FACILITY = "Nancy Grace Roman Space Telescope"
DOE = paper("Doe et al. 2027")


def _at(day, month=11):
    return dt.datetime(2026, month, day, tzinfo=dt.UTC)


# ---- a night after Roman's first discoveries --------------------------------------------------


@pytest.fixture
def night(empty_catalog):
    """One rebuild over a small catalog: two planets credited to Roman (one found by microlensing,
    one by transit, neither host with a TIC number), a Kepler planet and an old OGLE one. Roman
    has imaged the microlensing host twice and the Kepler host once."""
    lens = {"pl_name": "TEST-2027-BLG-1L b", "hostname": "TEST-2027-BLG-1L", "ra": "267.9",
            "dec": "-29.2", "disc_facility": FACILITY, "discoverymethod": "Microlensing",
            "disc_year": "2027", "pl_bmasse": "3.2", "pl_bmassprov": "Mass",
            "pl_orbsmax": "2.4", "st_mass": "0.31", "sy_dist": "7000"}
    transit = {"pl_name": "TEST-R1 b", "hostname": "TEST-R1", "ra": "268.4", "dec": "-29.9",
               "disc_facility": FACILITY, "discoverymethod": "Transit", "disc_year": "2028",
               "pl_orbper": "3.1", "pl_rade": "11.4"}
    kepler = {"pl_name": "Kepler-9001 b", "hostname": "Kepler-9001", "tic_id": "TIC 990000009",
              "ra": "290.0", "dec": "44.0", "disc_facility": "Kepler", "disc_year": "2016",
              "discoverymethod": "Transit", "pl_orbper": "9.1", "pl_rade": "2.2"}
    ogle = {"pl_name": "OGLE-1999-BLG-9L b", "hostname": "OGLE-1999-BLG-9L", "ra": "270.0",
            "dec": "-28.0", "disc_facility": "OGLE", "discoverymethod": "Microlensing",
            "disc_year": "2005", "pl_bmasse": "900", "pl_bmassprov": "Mass"}
    land(empty_catalog, "pscomppars",
         {**lens, "pl_rade": "1.6", "pl_rade_reflink": CALCULATED, "pl_bmasse_reflink": DOE},
         transit, kepler, ogle)
    land(empty_catalog, "ps", *({**p, "pl_refname": DOE, "soltype": "Published Confirmed"}
                                for p in (lens, transit, kepler, ogle)))

    run = empty_catalog.execute(
        "INSERT INTO ingest_run (source, endpoint, started_at, finished_at, status) "
        "VALUES ('mast', 'roman_exposures', now(), %s, 'ok') RETURNING ingest_run_id",
        (_at(20, 12),)).fetchone()[0]
    for key, ra, dec, program, days in (
        ("bulge", 267.9, -29.2, 1043, (15, 16)), ("kepler", 290.0, 44.0, 1087, (9,)),
    ):
        pointing = empty_catalog.execute(
            "INSERT INTO roman_pointing (pointing_key, ra_deg, dec_deg, outlined_from) "
            "VALUES (%s, %s, %s, now()) RETURNING pointing_id", (key, ra, dec)).fetchone()[0]
        empty_catalog.execute(
            "INSERT INTO roman_footprint VALUES (%s, 1, %s)",
            (pointing, [ra - .07, dec - .06, ra + .07, dec - .06, ra + .07, dec + .06,
                        ra - .07, dec + .06]))
        for n in days:
            empty_catalog.execute(
                "INSERT INTO roman_exposure VALUES (%s, 'v', %s, %s, 'COM', 'F146', %s, 54.7, "
                "true, 'PUBLIC', now(), %s, %s)",
                (f"r{program}_{n:04d}", program, f"Program {program}", _at(n), pointing, run))
    stats = run_pipeline(empty_catalog)
    assert (stats["roman_pointings"], stats["roman_stars"]) == (2, 2)
    empty_catalog.row_factory = dict_row
    return empty_catalog


@pytest.mark.db
def test_a_planet_roman_discovers_is_recognised_the_night_the_archive_lists_it(night):
    assert roman.summary(night)["discoveries"] == [
        {"name": "TEST-R1 b", "method": "Transit", "year": 2028},
        {"name": "TEST-2027-BLG-1L b", "method": "Microlensing", "year": 2027},
    ]


@pytest.mark.db
def test_its_page_has_what_a_microlensing_planet_is_known_by(night):
    t = queries.resolve_target(night, "TEST-2027-BLG-1L b")
    assert t["discovery"] == {"method": "Microlensing", "year": 2027, "facility": FACILITY}
    planet, star = t["candidate"], t["star"]
    assert planet["disposition"] == "CONFIRMED"
    assert (planet["planet_mass_me"], planet["semi_major_axis_au"]) == (3.2, 2.4)
    assert (planet["planet_radius_re"], planet["qualifiers"]) == (
        1.6, {"planet_radius_re": "calculated"})
    assert planet["period_days"] is None
    assert (star["tic_id"], star["mstar_msun"], star["distance_pc"]) == (None, 0.31, 7000)
    assert {k: t["roman"][k] for k in ("n_exposures", "filters", "first_at")} == {
        "n_exposures": 2, "filters": ["F146"], "first_at": "2026-11-15T00:00:00+00:00"}
    assert t["conflict_attributes"] == []
    # a planet Roman has not looked at says so
    assert queries.resolve_target(night, "TEST-R1 b")["roman"] is None


@pytest.mark.db
def test_its_head_and_its_place_in_the_sitemap(night):
    facts = queries.target_head_facts(night, "TEST-2027-BLG-1L b")
    head = compose(facts, ORIGIN)
    assert "Mass of 3.2 Earth masses." in head["description"]
    text = " ".join(b.get("text", "") for b in dossier_body(facts)["blocks"])
    assert f"Discovered by {FACILITY} in 2027 (microlensing)." in text
    assert "Distance 7000 parsecs (22,800 light-years)." in text
    assert "an estimated radius of 1.6 Earth radii" in text
    listed = {r["name"]: r["reason"] for r in queries.sitemap_targets(night)}
    assert listed["TEST-2027-BLG-1L b"] == listed["TEST-R1 b"] == "confirmed"


@pytest.mark.db
def test_the_summary_counts_stars_planets_and_exposures(night):
    s = roman.summary(night)
    assert s["exposures"] == {"total": 3, "first_at": "2026-11-09T00:00:00+00:00",
                              "last_at": "2026-11-16T00:00:00+00:00"}
    assert s["coverage"] == {
        "stars": 4, "stars_imaged": 2, "hosts_imaged": 2, "planets": 4, "planets_imaged": 2,
        "microlensing": 2, "microlensing_imaged": 1}
    assert [(p["program"], p["stars"], p["exposures"]) for p in s["programs"]] == [
        (1043, 1, 2), (1087, 1, 1)]
    assert s["checked_at"] == "2026-12-20T00:00:00+00:00"


@pytest.mark.db
def test_the_list_is_by_exposures_and_filtered_by_what_the_star_hosts(night):
    def hosts(kind, limit=50, offset=0):
        page = roman.targets(night, kind, limit, offset)
        return [r["host"] for r in page["rows"]], page["total"]

    assert hosts("planets") == (["TEST-2027-BLG-1L", "Kepler-9001"], 2)
    assert hosts("microlensing") == (["TEST-2027-BLG-1L"], 1)
    assert hosts("candidates") == ([], 0)
    assert hosts("all", limit=1, offset=1) == (["Kepler-9001"], 2)
    row = roman.targets(night, "microlensing", 50, 0)["rows"][0]
    assert (row["n_exposures"], row["exposure_s"], row["n_programs"]) == (2, 109.4, 1)
    assert [(c["name"], c["disposition"], c["method"]) for c in row["candidates"]] == [
        ("TEST-2027-BLG-1L b", "CONFIRMED", "Microlensing")]


@pytest.mark.db
def test_a_stars_files_are_named_as_mast_names_them(night):
    page = roman.exposures(night, "TEST-2027-BLG-1L b", 1, 0)
    assert (page["host"], page["total"]) == ("TEST-2027-BLG-1L", 2)
    assert page["rows"] == [{
        "file_set": "r1043_0016_wfi01_f146", "detector": 1, "filter": "F146",
        "started_at": "2026-11-16T00:00:00+00:00", "exposure_s": 54.7, "program": 1043,
        "title": "Program 1043"}]
    assert roman.exposures(night, "TEST-2027-BLG-1L b", 1, 1)["rows"][0]["file_set"] == (
        "r1043_0015_wfi01_f146")
    # past the end the total still stands; a star Roman has not imaged has none
    past = roman.exposures(night, "TEST-2027-BLG-1L b", 1, 5)
    assert (past["rows"], past["total"]) == ([], 2)
    unseen = roman.exposures(night, "TEST-R1 b", 20, 0)
    assert (unseen["rows"], unseen["total"]) == ([], 0)
    assert roman.exposures(night, "no-such-planet", 20, 0) is None


@pytest.mark.db
def test_the_map_places_stars_by_their_offset_from_the_fields_centre(night):
    fields = {f["key"]: f for f in roman.sky(night)["fields"]}
    # TEST-R1 is half a degree of RA east (26' on the sky) and 0.7 deg south (42', and a little
    # more on a flat map, where a line of equal declination bends towards the pole)
    bulge = {s[0]: s[1:] for s in fields["bulge"]["stars"]}
    assert bulge["TEST-2027-BLG-1L"] == [0, 0, 2]
    assert bulge["TEST-R1"] == [26.0, -42.1, 0]
    assert set(bulge) == {"TEST-2027-BLG-1L", "TEST-R1", "OGLE-1999-BLG-9L"}
    assert (fields["bulge"]["imaged"], len(fields["bulge"]["outlines"])) == (1, 1)
    assert [s[0] for s in fields["kepler"]["stars"]] == ["Kepler-9001"]
    assert fields["kepler"]["outlines"] == []


@pytest.mark.db
def test_twin_rows_of_a_star_are_one_host(night):
    """A Kepler host whose coordinates did not match its TIC star is in the graph twice, with
    the same planets under both (see test_api_conflicts_dedupe.py). It counts and lists once."""
    before = roman.summary(night)["coverage"]
    night.execute(
        """
        WITH twin AS (
            INSERT INTO star (canonical_name, ra_deg, dec_deg)
            SELECT canonical_name, ra_deg, dec_deg FROM star WHERE canonical_name = 'Kepler-9001'
            RETURNING star_id
        ), planet AS (
            INSERT INTO candidate (star_id, canonical_name, disposition)
            SELECT star_id, 'Kepler-9001 b', 'CONFIRMED' FROM twin
        )
        INSERT INTO star_roman
        SELECT twin.star_id, r.n_exposures, r.first_at, r.last_at, r.exposure_s, r.filters,
               r.programs, r.pointing_ids, r.detectors
        FROM twin, star_roman r JOIN star s USING (star_id)
        WHERE s.canonical_name = 'Kepler-9001'
        """)
    assert night.execute("SELECT count(*) AS n FROM star_roman").fetchone()["n"] == 3
    assert roman.summary(night)["coverage"] == before
    page = roman.targets(night, "planets", 50, 0)
    assert ([r["host"] for r in page["rows"]], page["total"]) == (
        ["TEST-2027-BLG-1L", "Kepler-9001"], 2)
    assert roman.exposures(night, "Kepler-9001 b", 20, 0)["total"] == 1


# ---- before the first pull -------------------------------------------------------------------


@pytest.mark.db
def test_a_migrated_database_with_no_roman_data_yet_answers_with_zeros(empty_catalog):
    """The hours between a deploy and the first nightly: the tables exist and are empty."""
    empty_catalog.row_factory = dict_row
    s = roman.summary(empty_catalog)
    assert s["exposures"] == {"total": 0, "first_at": None, "last_at": None}
    assert s["coverage"]["stars_imaged"] == 0 and s["discoveries"] == [] and s["programs"] == []
    assert s["checked_at"] is None
    assert [f["stars"] for f in roman.sky(empty_catalog)["fields"]] == [[], []]
    assert roman.targets(empty_catalog, "planets", 50, 0)["total"] == 0
    body = roman.page_body(s, "Roman telescope")
    text = " ".join(b.get("text", "") for b in body["blocks"])
    assert "So far" not in text and "launched on August 30, 2026" in text


# ---- the page's head and text ----------------------------------------------------------------


SUMMARY = {
    "launched": roman.LAUNCHED, "checked_at": "2026-12-21T19:20:00+00:00",
    "exposures": {"total": 15096, "first_at": "2026-09-15T01:00:00+00:00",
                  "last_at": "2026-12-20T05:00:00+00:00"},
    "coverage": {"stars": 17512, "stars_imaged": 7756, "hosts_imaged": 1931, "planets": 6588,
                 "planets_imaged": 2727, "microlensing": 296, "microlensing_imaged": 58},
    "programs": [], "discoveries": [], "milestones": [dict(m) for m in roman.MILESTONES],
    "milestones_as_of": roman.MILESTONES_AS_OF,
}


def _text(body) -> str:
    return " ".join([b.get("text", "") for b in body["blocks"]]
                    + [i["text"] for b in body["blocks"] for i in b.get("items", [])])


def test_the_page_says_what_is_covered_in_plain_numbers():
    text = _text(roman.page_body(SUMMARY, "h"))
    assert ("7,756 of the 17,512 stars in this catalog fall inside at least one of 15,096 public, "
            "calibrated exposures taken from September 15, 2026 to December 20, 2026.") in text
    assert "1,931 of them host confirmed planets, 2,727 planets in all." in text
    assert "No planet in the NASA Exoplanet Archive is credited to Roman yet." in text
    assert "Launch: August 30, 2026." in text
    assert "Science operations begin: January 1, 2027 (planned)." in text


def test_the_first_discoveries_are_linked_to_their_pages():
    found = [{"name": "TEST-R1 b", "method": "Transit", "year": 2028}]
    body = roman.page_body({**SUMMARY, "discoveries": found}, "h")
    listed = next(b for b in body["blocks"] if b.get("title") == "Planets discovered by Roman")
    assert listed["items"] == [{"href": "/target/TEST-R1%20b", "text": "TEST-R1 b"}]
    assert "credited to Roman yet" not in _text(body)


def test_the_head_is_the_routes_own_with_the_numbers_in_its_body():
    entry = match("/roman")
    assert entry is not None and entry["pattern"] == roman.PATH
    head = roman.page_head(SUMMARY, ORIGIN, entry["title"], entry["description"], "h")
    assert (head["canonical_path"], head["title"]) == ("/roman", entry["title"])
    assert head["jsonld"]["url"] == f"{ORIGIN}/roman"


def test_a_head_that_cannot_be_read_gives_way_to_the_generic_one(monkeypatch):
    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(roman, "cached_summary", down)
    assert roman.lookup_head(ORIGIN) is None


def test_a_planned_date_is_never_written_as_done():
    """MILESTONES is edited by hand. A date after the day it was last checked is a plan."""
    for m in roman.MILESTONES:
        assert m["done"] == (m["start"] <= roman.MILESTONES_AS_OF), m["title"]
        assert m["end"] is None or m["end"] > m["start"]
        assert m["source"].startswith("https://roman-docs.stsci.edu/")
    starts = [m["start"] for m in roman.MILESTONES]
    assert starts == sorted(starts)


# ---- over HTTP -------------------------------------------------------------------------------


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from api.main import app

    return TestClient(app)


@pytest.mark.db
def test_the_endpoints_answer_on_any_migrated_database(client):
    s = client.get("/api/roman")
    assert s.status_code == 200
    assert set(s.json()) == {"launched", "checked_at", "exposures", "coverage", "programs",
                             "discoveries", "milestones", "milestones_as_of"}
    sky = client.get("/api/roman/sky").json()
    assert [f["key"] for f in sky["fields"]] == ["kepler", "bulge"]
    for kind in roman.KINDS:
        page = client.get("/api/roman/targets", params={"kind": kind, "limit": 2}).json()
        assert (page["kind"], page["limit"], page["offset"]) == (kind, 2, 0)
        assert len(page["rows"]) <= 2


@pytest.mark.db
def test_a_request_the_list_cannot_answer_is_refused(client):
    for params in ({"kind": "moons"}, {"limit": 0}, {"limit": 201}, {"offset": -1},
                   {"offset": 1_000_001}):
        assert client.get("/api/roman/targets", params=params).status_code == 422, params
    assert client.get("/api/target/no-such-planet/roman").status_code == 404


def test_without_a_database_the_page_is_told_so(monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app

    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(roman, "cached_summary", down)
    monkeypatch.setattr(roman, "cached_sky", down)
    for path in ("/api/roman", "/api/roman/sky"):
        r = TestClient(app).get(path)
        assert (r.status_code, r.json()["detail"]) == (503, "the catalog is unavailable")
