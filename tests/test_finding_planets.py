"""Finding a planet and linking to it, asked of a planted graph: the search, the resolver behind
every address, and the address that every list gives with the planets it names.

How a typed text is read is tests/test_spellings.py, without a database."""

import re
from pathlib import Path

import pytest
from psycopg.rows import dict_row

from api import papers, queries, roman
from api.deps import bounded_db
from api.routers import lightcurves, twoskies
from api.spellings import squash
from identity import assertions, build, resolve
from tests.archive_rows import land

pytestmark = pytest.mark.db


@pytest.fixture
def graph(clean_graph):
    """clean_graph with the dict rows api.queries expects."""
    clean_graph.row_factory = dict_row
    return clean_graph


def _star(db, name: str, tic: int | None = None, ra=None, dec=None, **numbers: str) -> int:
    """A star; ``numbers`` are its identifiers by kind, and its TIC number is one of them."""
    star = db.execute(
        "INSERT INTO star (tic_id, canonical_name, ra_deg, dec_deg) VALUES (%s, %s, %s, %s) "
        "RETURNING star_id", (tic, name, ra, dec)).fetchone()["star_id"]
    for kind, value in ((numbers | {"tic": str(tic)}) if tic else numbers).items():
        _goes_by(db, "star_id", star, kind, value)
    return star


def _planet(db, star: int, name: str, disposition="CONFIRMED", period=None, **ids: str) -> int:
    """A candidate; ``ids`` are its identifiers by kind, ``also`` being another name of it."""
    planet = db.execute(
        "INSERT INTO candidate (star_id, canonical_name, disposition, period_days) "
        "VALUES (%s, %s, %s, %s) RETURNING candidate_id", (star, name, disposition, period)
    ).fetchone()["candidate_id"]
    for kind, value in ids.items():
        _goes_by(db, "candidate_id", planet, "name" if kind == "also" else kind, value)
    return planet


def _goes_by(db, column: str, owner: int, kind: str, value: str) -> None:
    db.execute(f"INSERT INTO entity_identifier ({column}, id_type, id_value, source) "
               "VALUES (%s, %s, %s, 'nea')", (owner, kind, value))


def _plant(db) -> None:
    """Stars and planets as the catalogs name them."""
    toi700 = _star(db, "TOI-700", tic=150428135)
    _planet(db, toi700, "TOI-700 b", toi="700.03")
    _planet(db, toi700, "TOI-700 c", toi="700.01")
    _planet(db, toi700, "TOI-700 d", toi="700.02")
    # by name it comes before all of TOI-700's planets
    _planet(db, _star(db, "TIC 990000001", tic=990000001), "TOI 7001.01", "CANDIDATE",
            toi="7001.01")
    trappist = _star(db, "TRAPPIST-1", tic=278892590, gaia_dr3="Gaia DR3 2635476908753563008")
    _planet(db, trappist, "TRAPPIST-1 b")
    _planet(db, trappist, "TRAPPIST-1 c")
    kepler227 = _star(db, "Kepler-227", kic="10797460")
    _planet(db, kepler227, "Kepler-227 b", koi="K00752.01")
    _planet(db, kepler227, "Kepler-227 c", koi="K00752.02")
    # NASA goes on calling the star KOI-351, and only its planets have the name everybody uses
    kepler90 = _star(db, "KOI-351", kic="11442793")
    _planet(db, kepler90, "KOI-351 b", also="Kepler-90 b", koi="K00351.06")
    _planet(db, kepler90, "KOI-351 c", also="Kepler-90 c", koi="K00351.05")
    _planet(db, _star(db, "Kepler-907"), "KOI K01613.02", "CANDIDATE", koi="K01613.02")
    _planet(db, _star(db, "51 Peg"), "51 Peg b")
    _planet(db, _star(db, "Gaia-4"), "Gaia-4 b")
    _planet(db, _star(db, "HD 209458"), "HD 209458 b", also="HD 209458 Ab")
    _planet(db, _star(db, "BD+20 2457"), "BD+20 2457 b")


def _opens(db, address: str) -> str | None:
    """The name of the planet that ``address`` opens."""
    cid = queries._resolve_candidate_id(db, address)
    if cid is None:
        return None
    return db.execute("SELECT canonical_name AS name FROM candidate WHERE candidate_id = %s",
                      (cid,)).fetchone()["name"]


def _finds(db, text: str, limit: int = 50) -> list[str]:
    return [r["target"] for r in queries.search_targets(db, text, limit)]


# ---- how people write a name ------------------------------------------------------------------


@pytest.mark.parametrize(("typed", "planet"), [
    ("Kepler-227b", "Kepler-227 b"),
    ("kepler 227 c", "Kepler-227 c"),
    ("TOI-700.01", "TOI-700 c"),
    ("TOI 700.02", "TOI-700 d"),
    ("700.01", "TOI-700 c"),
    ("KOI-752.01", "Kepler-227 b"),
    ("K00752.02", "Kepler-227 c"),
    ("TIC 278892590", "TRAPPIST-1 b"),
    ("TIC278892590", "TRAPPIST-1 b"),
    ("278892590", "TRAPPIST-1 b"),
    ("Gaia DR3 2635476908753563008", "TRAPPIST-1 b"),
    ("KIC 10797460", "Kepler-227 b"),
    ("51 Pegasi b", "51 Peg b"),
    ("Dimidium", "51 Peg b"),
    ("HD209458b", "HD 209458 b"),
    ("HD209458", "HD 209458 b"),
    ("Gaia-4 b", "Gaia-4 b"),
    ("TOI 700", "TOI-700 b"),
    ("KOI-752", "Kepler-227 b"),
    ("Kepler-90", "KOI-351 b"),
    ("kepler-90c", "KOI-351 c"),
    ("BD+20 2457", "BD+20 2457 b"),
    ("BD 20 2457 b", "BD+20 2457 b"),  # as a link to ?q=BD+20 2457 b arrives
    ("bd 20 2457", "BD+20 2457 b"),
])
def test_a_planet_is_found_and_opened_however_its_name_is_written(graph, typed, planet):
    _plant(graph)
    assert _opens(graph, typed) == planet
    assert _finds(graph, typed)[0] == planet


def test_what_the_text_names_comes_before_what_only_begins_with_it(graph):
    _plant(graph)
    # the four sort the other way round: a blank comes before a hyphen
    assert _finds(graph, "TOI 700") == ["TOI-700 b", "TOI-700 c", "TOI-700 d", "TOI 7001.01"]
    assert _finds(graph, "Kepler-90") == ["KOI-351 b", "KOI-351 c", "KOI K01613.02"]
    assert _finds(graph, "kepler-2") == ["Kepler-227 b", "Kepler-227 c"]
    assert _finds(graph, "209458") == ["HD 209458 b"]


def test_a_stars_planets_come_before_what_else_was_seen_at_it(graph):
    """By name alone, the first result for Kepler-16 was the eclipse of its two stars: a false
    positive with a KOI number, listed before the planet everybody knows."""
    star = _star(graph, "Kepler-16")
    _planet(graph, star, "KOI K01611.01", "FALSE_POSITIVE", koi="K01611.01")
    _planet(graph, star, "KOI K01611.03", None)
    _planet(graph, star, "KOI K01611.02", "CANDIDATE")
    _planet(graph, star, "Kepler-16 b")
    assert _finds(graph, "Kepler-16") == [
        "Kepler-16 b", "KOI K01611.01", "KOI K01611.02", "KOI K01611.03"]
    assert _finds(graph, "KOI-1611.01")[0] == "KOI K01611.01"  # what the text names still leads


def _lich(db) -> None:
    """A pulsar with a name of its own, and two planets that have one each."""
    star = _star(db, "PSR B1257+12", proper_name="Lich")
    for letter, name in (("b", "Draugr"), ("c", "Poltergeist")):
        _planet(db, star, f"PSR B1257+12 {letter}", also=f"Lich {letter}", proper_name=name)


@pytest.mark.parametrize(("typed", "planets"), [
    ("Poltergeist", ["PSR B1257+12 c"]),
    ("poltergeist", ["PSR B1257+12 c"]),
    ("polterg", ["PSR B1257+12 c"]),  # still being typed
    ("Lich", ["PSR B1257+12 b", "PSR B1257+12 c"]),
    ("Lich c", ["PSR B1257+12 c"]),
])
def test_a_name_of_its_own_finds_a_planet(graph, typed, planets):
    _plant(graph)
    _lich(graph)
    assert _finds(graph, typed) == planets
    assert _opens(graph, typed) == (None if typed == "polterg" else planets[0])


def test_a_text_and_a_letter_are_a_planet_and_no_other_name(graph):
    """What names a system is tried with the letter of every planet it can have. KOI and a t are
    Koit, the star of XO-4 b: it led the list for KOI, and /target/KOI was its page."""
    _plant(graph)
    _planet(graph, _star(graph, "XO-4", proper_name="Koit"), "XO-4 b", also="Koit b",
            proper_name="H\u00e4marik")
    assert _finds(graph, "KOI")[0] == "KOI-351 b"
    for unfinished in ("KOI", "koi-", "H\u00e4mari"):
        assert _opens(graph, unfinished) is None, unfinished
    for named in ("Koit", "koit", "Koit b", "KoitB", "H\u00e4marik"):
        assert _finds(graph, named) == ["XO-4 b"], named
        assert _opens(graph, named) == "XO-4 b", named


def test_a_name_is_shown_with_the_accents_it_has(graph):
    """NASA's tables write Gokturk, so that is stored beside the name and was the one shown."""
    _plant(graph)
    name = "G\u00f6kt\u00fcrk"
    _planet(graph, _star(graph, "WASP-52"), "WASP-52 b", spelling="Gokturk", proper_name=name)
    # the last one is how some papers and files write it: each letter, and its accent after it
    for typed in (name, name.lower(), "Go\u0308ktu\u0308rk"):
        assert [r["found_as"] for r in queries.search_targets(graph, typed)] == [name], typed
    assert _finds(graph, "gokturk") == ["WASP-52 b"]


def test_a_row_says_which_name_was_found_when_it_shows_another(graph):
    """Whoever typed Poltergeist read "PSR B1257+12 c" and could not know that this is it."""
    _plant(graph)
    _lich(graph)

    def found_as(text):
        return [r["found_as"] for r in queries.search_targets(graph, text)]

    assert found_as("polterg") == ["Poltergeist"]
    assert found_as("Lich") == ["Lich", "Lich"]
    assert found_as("KOI-752.01") == ["KOI K00752.01"]
    assert found_as("700.02") == ["TOI 700.02"]
    assert found_as("Kepler-90 c") == ["Kepler-90 c"]
    # Lich is the star, and Lich c a name of its planet
    for text, of_the_star in (("Lich", True), ("Lich c", False), ("polterg", False),
                              ("TRAPPIST-1", False)):
        assert {r["found_as_host"] for r in queries.search_targets(graph, text)} == {of_the_star}
    # the planet's name, its star's and the TIC number are there to read
    for text in ("51 Pegasi b", "Dimidium", "TRAPPIST-1", "TIC 278892590", "278892590"):
        assert set(found_as(text)) == {None}, text


def test_a_catalog_number_never_opens_the_row_of_that_number(graph):
    """/target/TIC 4351 is a star, and 4351 may be the number of any row tonight."""
    _plant(graph)
    row = queries._resolve_candidate_id(graph, "Gaia-4 b")
    for typed in (f"TIC {row}", f"tic-{row}", f"KIC{row}", f"EPIC {row}", f"TOI {row}"):
        assert _opens(graph, typed) is None, typed
    _planet(graph, _star(graph, "Other", tic=row), "Other b")
    assert _opens(graph, f"TIC {row}") == "Other b"
    assert _opens(graph, str(row)) == "Gaia-4 b"  # people have saved such addresses


def test_the_columns_hold_the_names_as_the_rules_squash_them(graph):
    names = ["Kepler-452 b", "PSR B1257+12 c", "OGLE-2005-BLG-390L b", "WD 1856+534 b", "2M1207 b"]
    star = _star(graph, "Some-1")
    for name in names:
        _planet(graph, star, name, also=f"Alias of {name}")
    for table, column in (("candidate", "canonical_name"), ("entity_identifier", "id_value"),
                          ("star", "canonical_name")):
        for r in graph.execute(f"SELECT {column} AS name, search_key FROM {table}").fetchall():
            assert r["search_key"] == squash(r["name"])


@pytest.mark.parametrize("text", ["\0", "TOI-700\0", "", "  ", "-"])
def test_a_text_that_names_nothing_finds_nothing(graph, text):
    """A NUL character used to reach Postgres, which refuses it: a server error."""
    _plant(graph)
    assert _finds(graph, text) == []
    assert queries.resolve_target(graph, text) is None
    assert queries.target_head_facts(graph, text) is None
    assert roman.exposures(graph, text, 10, 0) is None


# ---- one row per planet -----------------------------------------------------------------------


def test_a_planet_the_graph_holds_twice_is_listed_once(graph):
    """Kepler-444 is there under its TIC number and again under its KIC number, planets and all.
    Both rows of a planet opened the same page."""
    for star in (_star(graph, "Kepler-444", tic=394172596), _star(graph, "Kepler-444")):
        for letter in "bcd":
            _planet(graph, star, f"Kepler-444 {letter}")
    rows = queries.search_targets(graph, "Kepler-444")
    assert [r["target"] for r in rows] == ["Kepler-444 b", "Kepler-444 c", "Kepler-444 d"]
    assert {r["tic_id"] for r in rows} == {"394172596"}
    assert _finds(graph, "Kepler-444", limit=2) == ["Kepler-444 b", "Kepler-444 c"]


@pytest.mark.parametrize(("table", "row", "old_names"), [
    ("toi", {"tid": "990000001", "toi": "9001.01", "pl_orbper": "1134.6723963",
             "pl_tranmid": "2458712.3", "tfopwg_disp": "CP"},
     ["TOI 9001.01", "TOI-9001.01", "9001.01"]),
    ("cumulative", {"kepid": "9900001", "kepoi_name": "K09001.01", "koi_period": "1134.6723963",
                    "koi_time0bk": "3879.3"},
     ["KOI K09001.01", "KOI-9001.01", "K09001.01"]),
])
def test_the_old_name_of_a_joined_record_opens_the_planet(empty_catalog, table, row, old_names):
    """TESS lists TOI-2010 b at a multiple of its period. Until the two records were joined, the
    TOI had a page of its own, /target/TOI 2010.01, which people and search engines know."""
    host = {"hostname": "Test-1", "tic_id": "TIC 990000001", "ra": "10", "dec": "20"}
    named = {**host, "pl_name": "Test-1 b", "pl_tranmid": "2458712.3"}
    label = {"toi": "TESS Project Candidate",
             "cumulative": "Kepler Project Candidate (q1_q17_dr25_koi)"}[table]
    land(empty_catalog, "ps",
         {**named, "default_flag": "1", "soltype": "Published Confirmed", "pl_orbper": "141.834"},
         {**named, "default_flag": "0", "soltype": label, "pl_orbper": "1134.6723963"})
    land(empty_catalog, table, {"ra": "10", "dec": "20", **row})
    build.build(empty_catalog)
    assertions.extract(empty_catalog)
    resolve.resolve(empty_catalog)
    empty_catalog.row_factory = dict_row
    names = empty_catalog.execute("SELECT canonical_name AS name FROM candidate").fetchall()
    assert names == [{"name": "Test-1 b"}]
    for typed in old_names:
        assert _opens(empty_catalog, typed) == "Test-1 b", typed
        assert _finds(empty_catalog, typed) == ["Test-1 b"], typed


# ---- links that outlive the rebuild -----------------------------------------------------------


def _claim(db, run: int, column: str, owner: int, attribute: str, value: str, source: str,
           key: str = "k", ref: str | None = None) -> None:
    db.execute(
        f"INSERT INTO source_assertion ({column}, source_key, source_ref, attribute, value, "
        "source, observed_at, ingest_run_id) VALUES (%s, %s, %s, %s, %s, %s, now(), %s)",
        (owner, key, ref, attribute, value, source, run))


def _plant_disputes(db) -> None:
    """One planet on every list of the site: disputed in its verdict, its size, its period and its
    star's temperature, with a sibling that is new, with its signal listed again on the star next to
    it, with a new paper that gives it another mass, and picked for the light-curve check."""
    run = db.execute(
        "INSERT INTO ingest_run (source, endpoint, started_at, status) "
        "VALUES ('t', 't', now(), 'ok') RETURNING ingest_run_id").fetchone()["ingest_run_id"]
    star = _star(db, "Test-1", tic=990000001, ra=10, dec=20)
    b = _planet(db, star, "Test-1 b", period=5.5, toi="9001.01")
    c = _planet(db, star, "Test-1 c")
    _planet(db, _star(db, "TIC 990000002", tic=990000002, ra=10.0001, dec=20), "TOI 9002.01",
            "FALSE_POSITIVE", period=5.5, toi="9002.01")
    for attribute, archive, tess in (("disposition", "CONFIRMED", "FP"),
                                     ("planet_radius_re", "1.0", "2.0"),
                                     ("period_days", "5.5", "11.0")):
        _claim(db, run, "candidate_id", b, attribute, archive, "pscomppars")
        _claim(db, run, "candidate_id", b, attribute, tess, "nea_toi")
    _claim(db, run, "star_id", star, "teff_k", "5000", "pscomppars")
    _claim(db, run, "star_id", star, "teff_k", "6500", "nea_toi")
    for planet, name, ref, day, mass in ((b, "Test-1 b", "Old 2020", "2020-01-02", "5"),
                                         (b, "Test-1 b", "New 2026", "2026-11-05", "8"),
                                         (c, "Test-1 c", "New 2026", "2026-11-05", "3")):
        db.execute("INSERT INTO raw_ps (pl_name, pl_refname, pl_pubdate, soltype, extra, "
                   "ingest_run_id) VALUES (%s, %s, %s, 'Published Confirmed', "
                   "jsonb_build_object('releasedate', %s::text), %s)",
                   (name, ref, day[:7], day, run))
        _claim(db, run, "candidate_id", planet, "planet_mass_me", mass, "ps", name, ref)


def _links(db) -> list[tuple[str, str, str | None]]:
    """(list, planet, address) of every row that names a planet."""
    dossier = queries.resolve_target(db, "Test-1 b")
    planet = dossier["candidate"]
    lately = papers.latest_papers(db)
    lists = {
        **{kind: queries.list_conflicts(db, kind)["rows"] for kind in queries.CONFLICT_TYPES},
        "search": queries.search_targets(db, "Test-1"),
        "dossier": [planet],
        "siblings": dossier["sibling_candidates"],
        "same signal": dossier["same_signal"],
        "conflicts of one": [queries.target_conflicts(db, "Test-1 b")],
        "changed numbers": lately["changed"],
        "new planets": lately["new"],
        "light curves": lightcurves._load(db),
        "follow-up": twoskies.targets(db, 24)["targets"],
    }
    assert all(lists.values()), "a list without a row proves nothing"
    return [(where, r.get("target") or r.get("name") or r.get("candidate"), r["preferred_id"])
            for where, rows in lists.items() for r in rows]


def test_every_list_links_to_an_address_that_outlives_the_rebuild(graph):
    graph.execute("DELETE FROM pipeline_run")
    graph.execute("DELETE FROM target")
    graph.execute("INSERT INTO target (tic_id, toi, cohort, stratum, select_rule) "
                  "VALUES (990000001, '9001.01', 'gold_planet', 'test', 'test')")
    _plant_disputes(graph)
    before = _links(graph)
    number = queries._resolve_candidate_id(graph, "Test-1 b")
    # the nightly rebuild: every table filled again from its first row, and tonight one more
    # planet comes first, so each number now stands for another planet than yesterday
    graph.execute("TRUNCATE merge_log, source_assertion, entity_identifier, candidate, star "
                  "RESTART IDENTITY CASCADE")
    for n in range(number):
        _planet(graph, _star(graph, f"New-{n}"), f"New-{n} b")
    _plant_disputes(graph)
    assert _opens(graph, str(number)) != "Test-1 b"
    assert {where for where, _planet_name, _address in before} == {
        *queries.CONFLICT_TYPES, "search", "dossier", "siblings", "same signal",
        "conflicts of one", "changed numbers", "new planets", "light curves", "follow-up"}
    for where, planet, address in before:
        assert _opens(graph, address) == planet, where
    assert _links(graph) == before


def test_a_planet_without_an_address_of_its_own_says_so(graph):
    """Three stars called Kepler-9 with nothing to tell them apart, and a planet b on each: the
    name opens the first, the second has its KOI number, and the third only its row's number."""
    ids = [_planet(graph, _star(graph, "Kepler-9"), "Kepler-9 b", **own)
           for own in ({}, {"koi": "K00377.01"}, {})]
    rows = [{"candidate_id": i} for i in (*ids, None, ids[0])]
    queries.with_preferred_ids(graph, rows)
    assert [r["preferred_id"] for r in rows] == [
        "Kepler-9 b", "K00377.01", None, None, "Kepler-9 b"]
    # the page's canonical is the same address
    for i, row in zip(ids, rows, strict=False):
        assert queries.target_head_facts(graph, str(i))["preferred_id"] == row["preferred_id"]


def test_a_request_does_not_wait_for_postgres_to_compile_its_queries():
    """A search that fills its list took 1.2 s on the real graph, and 0.06 s without the compiling.
    A connection lives for one request, so the next one paid the same again."""
    with bounded_db() as db:
        assert db.execute("SHOW jit").fetchone()["jit"] == "off"


# ---- the built catalog ------------------------------------------------------------------------


@pytest.mark.graph
def test_the_examples_on_the_search_page_are_real_disagreements(db_conn):
    """Each names a planet and what is said of it. The two values it quotes must both count."""
    quoted = {
        "TOI-1836 c": ("disposition", "FP", "CONFIRMED"),
        "Kepler-1517 b": ("disposition", "FP", "CONFIRMED"),
        "55 Cnc e": ("period_days", 0.7365, 2.8),  # 0.7365 days are 17.7 hours
        "Kepler-444 e": ("planet_radius_re", 0.5, 86.5),
        "K2-52 b": ("teff_k", 3260, 7147),
    }
    page = (Path(__file__).resolve().parent.parent / "web/src/views/Search.tsx").read_text()
    assert re.findall(r'\{ planet: "([^"]+)", about: ', page) == list(quoted)
    db_conn.row_factory = dict_row
    by_source = {}
    for planet, (attribute, *values) in quoted.items():
        dossier = queries.resolve_target(db_conn, planet)
        assert dossier["candidate"]["name"] == planet
        assert attribute in dossier["conflict_attributes"], planet
        said = next(a for a in dossier["attributes"] if a["attribute"] == attribute)["assertions"]
        by_source[planet] = {a["source"]: a["value"] for a in said}
        counted = [a["value"] for a in said if a["set_aside"] is None]
        for value in values:
            assert any(c == value if isinstance(value, str) else
                       float(c) == pytest.approx(value, rel=0.005) for c in counted), planet
    # "confirmed by Kepler, a false positive to TESS"
    said = by_source["Kepler-1517 b"]
    assert (said["koi"], said["nea_toi"]) == ("CONFIRMED", "FP")
