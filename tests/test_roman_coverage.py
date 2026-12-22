"""Which catalogued stars Roman has imaged (identity/roman.py): the geometry, and what counts."""

import datetime as dt
import tracemalloc

import numpy as np
import pytest

from identity import roman
from scripts.build_graph import run_pipeline
from tests.archive_rows import land

SQUARE = np.array([[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]])


@pytest.mark.parametrize("quad", [SQUARE, SQUARE[::-1]], ids=["anticlockwise", "clockwise"])
def test_a_point_is_inside_whichever_way_the_corners_run(quad):
    points = np.array([[0, 0], [0.99, -0.99], [1.01, 0], [0, -1.5], [5, 5]], float)
    assert roman.which(points, quad[None]).tolist() == [0, 0, -1, -1, -1]


def test_which_names_the_quadrilateral_a_point_is_in():
    quads = np.stack([SQUARE, SQUARE + [3, 0], SQUARE + [0, 3]])
    points = np.array([[3, 0], [0, 3], [0, 0], [1.5, 0]], float)
    assert roman.which(points, quads).tolist() == [1, 2, 0, -1]


def _tile(ra0, dec0, east, north, half=0.0625):
    """Corners (ra, dec pairs) of a detector-sized square, ``east`` and ``north`` degrees from a
    pointing: laid out on the sky, not in RA and Dec, so it is as wide at the pole as anywhere."""
    out = []
    for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        out += _sky(ra0, dec0, east + dx * half, north + dy * half)
    return out


def _sky(ra0, dec0, east, north):
    """The RA and Dec of a point ``east`` and ``north`` degrees from (ra0, dec0) on its tangent
    plane, by vectors, so that neither 0h nor the pole is special."""
    centre = roman._unit(np.array(ra0), np.array(dec0))
    a = np.radians(ra0)
    e = np.array([-np.sin(a), np.cos(a), 0.0])
    p = centre + np.radians(east) * e + np.radians(north) * np.cross(centre, e)
    p /= np.linalg.norm(p)
    return [float(np.degrees(np.arctan2(p[1], p[0])) % 360), float(np.degrees(np.arcsin(p[2])))]


@pytest.mark.parametrize(
    ("ra0", "dec0"),
    [(290.67, 44.5), (267.9, -29.2), (0.01, 0.0), (359.99, 12.0), (120.0, 89.8), (45.0, -88.0)],
    ids=["kepler", "bulge", "0h", "just-before-0h", "north-pole", "near-south-pole"],
)
def test_stars_are_placed_on_the_right_detector_anywhere_on_the_sky(ra0, dec0):
    # two detectors with a gap of 0.02 deg between them, as the real array has
    detectors, corners = [4, 7], [_tile(ra0, dec0, 0.0, 0.0), _tile(ra0, dec0, 0.145, 0.0)]
    stars = np.array([
        _sky(ra0, dec0, 0.0, 0.0),         # on detector 4
        _sky(ra0, dec0, -0.06, 0.06),      # its corner
        _sky(ra0, dec0, 0.145, -0.05),     # on detector 7
        _sky(ra0, dec0, 0.0725, 0.0),      # in the gap
        _sky(ra0, dec0, 0.0, 0.07),        # just above detector 4
        _sky(ra0, dec0, -0.5, 0.3),        # in reach, on no detector
        [(ra0 + 180) % 360, -dec0],        # the other side of the sky
    ])
    hits = roman.imaged(np.arange(10, 17), stars[:, 0], stars[:, 1],
                        [(99, ra0, dec0, detectors, corners)])
    assert hits == [(10, 99, 4), (11, 99, 4), (12, 99, 7)]


def test_the_reach_covers_the_whole_array_from_its_first_detector():
    """A star on the farthest detector's far corner (0.66 deg from WFI01) is still looked at."""
    far = _tile(290.0, 44.0, 0.60, 0.14)
    star = _sky(290.0, 44.0, 0.655, 0.10)
    hits = roman.imaged(np.array([1]), np.array([star[0]]), np.array([star[1]]),
                        [(5, 290.0, 44.0, [18], [far])])
    assert hits == [(1, 5, 18)]


# ---- in the database -------------------------------------------------------------------------


def _t(day, hour=0):
    return dt.datetime(2026, 11, day, hour, tzinfo=dt.UTC)


@pytest.fixture
def sky(clean_graph):
    """Two stars in reach of two pointings, on an otherwise empty graph (rolled back).

    Pointing 1 has both stars on a detector; pointing 2, a week later, only Kepler-1."""
    conn = clean_graph
    conn.execute("TRUNCATE roman_pointing, roman_exposure, roman_footprint")
    run = conn.execute("INSERT INTO ingest_run (source, endpoint, started_at, status) "
                       "VALUES ('t', 't', now(), 'ok') RETURNING ingest_run_id").fetchone()[0]
    ids = {}
    for name, ra, dec in (("Kepler-1", 290.0, 44.0), ("Kepler-2", *_sky(290.0, 44.0, 0.145, 0)),
                          ("Kepler-3", 10.0, 10.0), ("Kepler-4", None, None)):
        ids[name] = conn.execute(
            "INSERT INTO star (canonical_name, ra_deg, dec_deg) VALUES (%s, %s, %s) "
            "RETURNING star_id", (name, ra, dec)).fetchone()[0]
    for key, east in (("one", 0.0), ("two", 0.01)):
        ra, dec = _sky(290.0, 44.0, east, 0)
        ids[key] = conn.execute(
            "INSERT INTO roman_pointing (pointing_key, ra_deg, dec_deg) VALUES (%s, %s, %s) "
            "RETURNING pointing_id", (key, ra, dec)).fetchone()[0]
        conn.execute("INSERT INTO roman_footprint VALUES (%s, 1, %s)",
                     (ids[key], _tile(ra, dec, 0, 0)))
    conn.execute("INSERT INTO roman_footprint VALUES (%s, 2, %s)",
                 (ids["one"], _tile(290.0, 44.0, 0.145, 0)))

    def expose(name, pointing, program, at, *, filter="F146", calibrated=True, access="PUBLIC"):
        conn.execute(
            "INSERT INTO roman_exposure VALUES (%s, 'v', %s, %s, 'COM', %s, %s, 50, %s, %s, "
            "now(), %s, %s)",
            (name, program, f"Program {program}", filter, at, calibrated, access, ids[pointing],
             run))

    return conn, ids, expose


COLUMNS = ("n_exposures", "first_at", "last_at", "exposure_s", "filters", "programs",
           "pointing_ids", "detectors")


def _cover(conn, star_id):
    row = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM star_roman WHERE star_id = %s",
                       (star_id,)).fetchone()
    return None if row is None else dict(zip(COLUMNS, row, strict=True))


@pytest.mark.db
def test_a_star_is_credited_with_every_public_calibrated_exposure_it_falls_in(sky):
    conn, ids, expose = sky
    expose("a", "one", 1087, _t(1))
    expose("b", "one", 1087, _t(1, 6), filter="F062")
    expose("c", "two", 1043, _t(8))
    # neither of these is an image anybody can open, so neither counts
    expose("raw", "one", 1087, _t(20), calibrated=False)
    expose("held", "two", 1043, _t(21), access="RESTRICTED")

    assert roman.cover(conn) == {"roman_pointings": 2, "roman_stars": 2}
    first = _cover(conn, ids["Kepler-1"])
    assert (first["n_exposures"], first["exposure_s"]) == (3, 150)
    assert (first["first_at"], first["last_at"]) == (_t(1), _t(8))
    assert first["filters"] == ["F062", "F146"]
    assert [(p["program"], p["title"], p["n"], p["filters"]) for p in first["programs"]] == [
        (1087, "Program 1087", 2, ["F062", "F146"]), (1043, "Program 1043", 1, ["F146"])]
    assert (first["pointing_ids"], first["detectors"]) == ([ids["one"], ids["two"]], [1, 1])

    second = _cover(conn, ids["Kepler-2"])
    assert (second["n_exposures"], second["pointing_ids"], second["detectors"]) == (
        2, [ids["one"]], [2])
    assert _cover(conn, ids["Kepler-3"]) is None  # 90 degrees away
    assert _cover(conn, ids["Kepler-4"]) is None  # no position to place it by


@pytest.mark.db
def test_a_pointing_with_nothing_public_covers_no_star(sky):
    conn, ids, expose = sky
    expose("held", "one", 1087, _t(1), access="PENDING")
    assert roman.cover(conn) == {"roman_pointings": 0, "roman_stars": 0}
    assert _cover(conn, ids["Kepler-1"]) is None


@pytest.mark.db
def test_covering_again_replaces_what_was_there(sky):
    conn, ids, expose = sky
    expose("a", "one", 1087, _t(1))
    roman.cover(conn)
    conn.execute("DELETE FROM roman_exposure")
    expose("c", "two", 1043, _t(8))
    assert roman.cover(conn)["roman_stars"] == 1
    assert _cover(conn, ids["Kepler-1"])["n_exposures"] == 1
    assert _cover(conn, ids["Kepler-2"]) is None


@pytest.mark.db
def test_an_empty_catalogue_or_an_unread_sky_is_no_error(clean_graph):
    clean_graph.execute("TRUNCATE roman_pointing, roman_exposure, roman_footprint")
    assert roman.cover(clean_graph) == {"roman_pointings": 0, "roman_stars": 0}


@pytest.mark.db
def test_the_outlines_are_read_a_few_pointings_at_a_time(sky):
    """The surveys will leave tens of thousands of outlined pointings, and the rebuild runs beside
    the site on a small server: the memory it needs must not grow with them."""
    conn, ids, expose = sky
    expose("a", "one", 1087, _t(1))
    conn.execute(
        "INSERT INTO roman_pointing (pointing_key, ra_deg, dec_deg) "
        "SELECT 'far ' || n, 100, -40 FROM generate_series(1, 2000) n")
    conn.execute(
        "INSERT INTO roman_exposure SELECT pointing_key, 'v', 1, 't', 'COM', 'F146', now(), 50, "
        "true, 'PUBLIC', now(), pointing_id, (SELECT min(ingest_run_id) FROM ingest_run) "
        "FROM roman_pointing WHERE pointing_key LIKE 'far %'")
    conn.execute(
        "INSERT INTO roman_footprint SELECT pointing_id, d, %s "
        "FROM roman_pointing, generate_series(1, 18) d WHERE pointing_key LIKE 'far %%'",
        (_tile(100.0, -40.0, 0, 0),))
    tracemalloc.start()
    try:
        assert roman.cover(conn) == {"roman_pointings": 2001, "roman_stars": 2}
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 5e6, f"{peak / 1e6:.0f} MB for 2,000 pointings"


@pytest.mark.db
def test_a_coverage_that_fails_costs_neither_the_graph_nor_the_last_coverage(
        empty_catalog, monkeypatch, capsys):
    """The catalogs are what the site is for. The night Roman's step breaks they are still
    refreshed, the pages show the coverage of the night before and the owner is told."""
    conn = empty_catalog
    imaged = {"pl_name": "Kepler-9002 b", "hostname": "Kepler-9002", "tic_id": "TIC 990000009",
              "ra": "290", "dec": "44"}
    land(conn, "pscomppars", imaged)
    run = conn.execute("SELECT max(ingest_run_id) FROM ingest_run").fetchone()[0]
    pointing = conn.execute("INSERT INTO roman_pointing (pointing_key, ra_deg, dec_deg) "
                            "VALUES ('one', 290, 44) RETURNING pointing_id").fetchone()[0]
    conn.execute("INSERT INTO roman_footprint VALUES (%s, 1, %s)",
                 (pointing, _tile(290.0, 44.0, 0, 0)))
    conn.execute("INSERT INTO roman_exposure VALUES ('a', 'v', 1087, 't', 'COM', 'F146', %s, 50, "
                 "true, 'PUBLIC', now(), %s, %s)", (_t(1), pointing, run))
    assert run_pipeline(conn)["roman_stars"] == 1

    # the next night another host is listed and takes the first star's number
    conn.execute("DISCARD TEMP")  # as the commit in between would
    land(conn, "pscomppars", {**imaged, "pl_name": "Kepler-9001 b", "hostname": "Kepler-9001",
                              "tic_id": "TIC 990000001", "ra": "10"}, imaged)
    monkeypatch.setattr(roman, "cover",
                        lambda conn: conn.execute("SELECT corners FROM no_such_table"))
    stats = run_pipeline(conn)
    assert (stats["stars"], stats["roman_stars"]) == (2, "1 kept from the last rebuild")
    assert conn.execute(
        "SELECT s.canonical_name, r.n_exposures, r.pointing_ids FROM star_roman r "
        "JOIN star s USING (star_id)").fetchall() == [("Kepler-9002", 1, [pointing])]
    assert "!! exo Roman coverage failed" in capsys.readouterr().out


@pytest.mark.db
def test_a_star_in_the_bulge_survey_costs_what_its_exposures_do(sky):
    """The survey takes a field every 12 minutes for months. Grouping by the star's list of
    pointings made every exposure carry the whole list through the sort, so the cost grew with the
    square of them."""
    conn, ids, expose = sky
    conn.execute(
        "INSERT INTO roman_pointing (pointing_key, ra_deg, dec_deg) "
        "SELECT 'day ' || n, 290, 44 FROM generate_series(1, 1000) n")
    conn.execute(
        "INSERT INTO roman_footprint SELECT pointing_id, 1, %s FROM roman_pointing "
        "WHERE pointing_key LIKE 'day %%'", (_tile(290.0, 44.0, 0, 0),))
    conn.execute(
        "INSERT INTO roman_exposure SELECT pointing_key || '/' || n, 'v', 1, 't', 'GBS', 'F146', "
        "now(), 50, true, 'PUBLIC', now(), pointing_id, (SELECT min(ingest_run_id) "
        "FROM ingest_run) FROM roman_pointing, generate_series(1, 20) n "
        "WHERE pointing_key LIKE 'day %'")
    conn.execute("SET LOCAL temp_file_limit = '40MB'")  # it wrote 206 MB for this one star
    assert roman.cover(conn) == {"roman_pointings": 1000, "roman_stars": 1}
    assert _cover(conn, ids["Kepler-1"])["n_exposures"] == 20_000
