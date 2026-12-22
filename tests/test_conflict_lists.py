"""The conflict lists with a filter on them, the list of periods, and a list as a CSV file.

On a small planted graph (clean_graph: truncated, and rolled back afterwards), which the API reads
too. That a list has one row per planet whatever twins the graph carries is the business of
tests/test_api_conflicts_dedupe.py, and what a cell of the file looks like that of
tests/test_conflict_csv.py.
"""

import csv
import datetime as dt
import io
import warnings

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from api import queries  # noqa: E402
from api.deps import get_db  # noqa: E402
from api.main import app  # noqa: E402
from api.routers import conflicts  # noqa: E402

pytestmark = [pytest.mark.db, pytest.mark.filterwarnings(r"ignore:Using `httpx`")]

client = TestClient(app)


class Plant:
    """Puts hosts and planets into the graph the way the nightly build does: a row, what it goes by
    in the catalogs, and what each source says of it as ``attribute=[(source, value, ...), ...]``,
    each value from a paper of its own unless ``paper`` names one. "1.2+-0.1" has a margin.
    """

    paper: str | None = None

    def __init__(self, conn):
        self.conn = conn
        self.run = self._new("ingest_run", source="t", endpoint="t", status="ok",
                             started_at=dt.datetime.now(dt.UTC))

    def _new(self, table, **row):
        return next(iter(self.conn.execute(
            f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))}) "
            "RETURNING *", list(row.values())).fetchone().values()))

    def _owned(self, column, owner, goes_by, claims):
        for id_type, id_value in goes_by.items():
            self._new("entity_identifier", **{column: owner}, id_type=id_type, id_value=id_value,
                      source="t")
        for attribute, said in claims.items():
            for source, *values in said:
                for n, value in enumerate(values):
                    value, _, margin = value.partition("+-")
                    self._new("source_assertion", **{column: owner}, source_key="k", source=source,
                              attribute=attribute, value=value, err_plus=margin or None,
                              err_minus=margin or None,
                              source_ref=self.paper or f"{source}'s paper {n}",
                              observed_at=dt.datetime.now(dt.UTC), ingest_run_id=self.run)
        return owner

    def host(self, name, tic=None, goes_by=None, **claims):
        star = self._new("star", tic_id=tic, canonical_name=name)
        tic_too = {"tic": str(tic)} if tic else {}
        return self._owned("star_id", star, {"name": name, **tic_too, **(goes_by or {})}, claims)

    def planet(self, star, name, goes_by=None, **claims):
        planet = self._new("candidate", star_id=star, canonical_name=name)
        return self._owned("candidate_id", planet, {"name": name, **(goes_by or {})}, claims)


@pytest.fixture
def graph(clean_graph):
    """An empty graph to plant in, which the API answers from as well."""
    clean_graph.row_factory = dict_row

    def read_the_planted_one():
        yield clean_graph

    app.dependency_overrides[get_db] = read_the_planted_one
    conflicts.first_disposition_page.reset()
    try:
        yield clean_graph
    finally:
        app.dependency_overrides.pop(get_db, None)
        conflicts.first_disposition_page.reset()


@pytest.fixture
def lists(graph):
    """Six planets that two catalogs judge differently, one of them for good (TOI-1836 c), and a
    host whose temperature is in dispute."""
    plant = Plant(graph)
    doubted = [("nea_toi", "APC"), ("ps", "Published Confirmed")]
    refuted = [("nea_toi", "FP"), ("ps", "Published Confirmed")]

    lp = plant.host("LP 714-47", 70899085, {"gaia_dr3": "Gaia DR3 3189306030970782208"})
    plant.planet(lp, "LP 714-47 b", {"toi": "442.01"}, disposition=doubted)
    kepler4 = plant.host("Kepler-4", goes_by={"kic": "11853905"})
    plant.planet(kepler4, "Kepler-4 b", {"koi": "K00007.01"}, disposition=doubted)
    toi1836 = plant.host("TOI-1836", 207468071)
    plant.planet(toi1836, "TOI-1836 b", {"toi": "1836.02"}, disposition=doubted)
    plant.planet(toi1836, "TOI-1836 c", {"toi": "1836.01"}, disposition=refuted)
    hd = plant.host("HD 209458", 420814525, {"hd": "HD 209458", "hip": "HIP 108859"})
    plant.planet(hd, "HD 209458 b", disposition=doubted)
    # 442 stands in the middle of its star's TIC number, and in nothing it is called by
    wasp = plant.host("WASP-9", 990442990)
    plant.planet(wasp, "WASP-9 b", disposition=doubted)
    peg = plant.host("51 Peg", teff_k=[("ps", "5000"), ("pscomppars", "5758")])
    plant.planet(peg, "51 Peg b")

    trappist = plant.host("TRAPPIST-1", 278892590,
                          teff_k=[("ps", "2400"), ("pscomppars", "2566")])
    plant.planet(trappist, "TRAPPIST-1 b")
    plant.planet(trappist, "TRAPPIST-1 e")
    return graph


def _found(db, ctype, **filters):
    """Each planet that the filters keep, with what the row says it was found as."""
    page = queries.list_conflicts(db, ctype, **filters)
    assert page["total"] == len(page["rows"])
    return {r["target"]: r["found_as"] for r in page["rows"]}


LP = "LP 714-47 b"


@pytest.mark.parametrize(("q", "found"), [
    # any part of the planet's name, whichever way it is written
    ("LP 714-47 b", {LP: None}),
    ("lp714", {LP: None}),
    ("714-47", {LP: None}),
    ("TOI\u20111836 C", {"TOI-1836 c": None}),  # the hyphen a web page prints
    # a TOI number, with or without the word; the row says why it is there
    ("TOI 442", {LP: "TOI 442.01"}),
    ("toi-442.01", {LP: "TOI 442.01"}),
    ("442", {LP: "TOI 442.01"}),
    ("1836", {"TOI-1836 b": None, "TOI-1836 c": None}),
    ("1836.02", {"TOI-1836 b": "TOI 1836.02"}),
    # a KOI number, as the KOI table pads it and as everybody else writes it
    ("K00007.01", {"Kepler-4 b": "KOI K00007.01"}),
    ("KOI-7.01", {"Kepler-4 b": "KOI K00007.01"}),
    ("koi 7", {"Kepler-4 b": "KOI K00007.01"}),
    # what the host goes by finds its planets
    ("TIC 207468071", {"TOI-1836 b": "TIC 207468071", "TOI-1836 c": "TIC 207468071"}),
    ("70899085", {LP: "TIC 70899085"}),
    ("KIC 11853905", {"Kepler-4 b": "KIC 11853905"}),
    ("HIP 108859", {"HD 209458 b": "HIP 108859"}),
    ("hd209458", {"HD 209458 b": None}),
    ("Gaia DR3 3189306030970782208", {LP: "Gaia DR3 3189306030970782208"}),
    # the middle of a number is no name
    ("99085", {}),
    ("nobody", {}),
])
def test_a_list_is_searched_by_whatever_a_planet_goes_by(lists, q, found):
    assert _found(lists, "disposition", q=q) == found


@pytest.mark.parametrize("q", ["%", "_", "\\", "LP_714", "714%b", "'; --"])
def test_what_is_typed_is_looked_for_as_it_stands(lists, q):
    assert _found(lists, "disposition", q=q) == {}


@pytest.mark.parametrize("q", ["", "  ", "-", "\x00"])
def test_a_blank_filter_keeps_the_whole_list(lists, q):
    assert len(_found(lists, "disposition", q=q)) == 6


@pytest.mark.parametrize(("q", "found"), [
    ("trappist", {"TRAPPIST-1 b": None}),
    ("TRAPPIST-1 e", {"TRAPPIST-1 b": "TRAPPIST-1 e"}),
    ("TIC 278892590", {"TRAPPIST-1 b": "TIC 278892590"}),
    ("LP 714", {}),
    # a constellation written out, and the name the planet was given
    ("51 Pegasi b", {"51 Peg b": None}),
    ("51 pegasi", {"51 Peg b": None}),
    ("Dimidium", {"51 Peg b": None}),
])
def test_a_list_of_hosts_is_searched_by_each_of_their_planets(lists, q, found):
    """Its row stands for the star and carries the name of one planet."""
    assert _found(lists, "teff", q=q) == found


def test_a_planet_with_a_twin_is_found_by_what_either_goes_by(graph):
    plant = Plant(graph)
    kepler = plant.host("Kepler-444", 394172596)
    plant.planet(kepler, "Kepler-444 e", disposition=[("ps", "Published Confirmed")])
    twin = plant.host("Kepler-444", goes_by={"kic": "6278762"})
    plant.planet(twin, "Kepler-444 e", {"koi": "K03158.05"},
                 disposition=[("koi", "FALSE POSITIVE")])
    for q, found_as in (("KOI-3158.05", "KOI K03158.05"), ("KIC 6278762", "KIC 6278762"),
                        ("TIC 394172596", "TIC 394172596"), ("Kepler-444", None)):
        assert _found(graph, "disposition", q=q) == {"Kepler-444 e": found_as}, q


def test_a_name_of_its_own_is_a_name_and_not_a_number(graph):
    """Its kind of identifier was taken for a catalog's word, as in "TOI 442": whoever typed "pro"
    on the way to Proxima got every planet with a name of its own, and no part of one found it."""
    plant = Plant(graph)
    star = plant.host("47 UMa", goes_by={"proper_name": "Chalawan"})
    plant.planet(star, "47 UMa b", {"proper_name": "Taphao Thong"},
                 planet_radius_re=[("ps", "1"), ("koi", "2")])
    eps = plant.host("eps Eri")
    plant.planet(eps, "eps Eri b", {"proper_name": "\u00c6gir", "spelling": "AEgir"},
                 planet_radius_re=[("ps", "1"), ("koi", "2")])
    for q in ("pro", "proper", "proper_name", "proper_name\u00c6"):
        assert _found(graph, "radius", q=q) == {}, q
    for q, found in (("Thong", {"47 UMa b": "Taphao Thong"}), ("chala", {"47 UMa b": "Chalawan"}),
                     ("\u00c6gir", {"eps Eri b": "\u00c6gir"}), ("aegir", {"eps Eri b": "AEgir"})):
        assert _found(graph, "radius", q=q) == found, q


def test_a_filter_on_one_planet_does_not_bring_its_neighbor(graph):
    plant = Plant(graph)
    star = plant.host("K2-1")
    for letter, toi in (("b", "11.01"), ("c", "12.01")):
        plant.planet(star, f"K2-1 {letter}", {"toi": toi},
                     planet_radius_re=[("ps", "1"), ("koi", "2")])
    assert _found(graph, "radius", q="TOI-12") == {"K2-1 c": "TOI 12.01"}
    assert _found(graph, "radius", q="K2-1") == {"K2-1 b": None, "K2-1 c": None}


@pytest.mark.parametrize(("q", "nested_loops"), [("lp 714", "off"), ("", "on")])
def test_the_names_are_read_once_however_many_rows_conflict(lists, q, nested_loops):
    """The planner expects one conflict where there are a thousand. While the first rebuild after a
    deploy had the tables doubled it read every name again for each of them, and "kepler" ran into
    the time limit. A page without a filter reads no names, and is faster without the setting."""
    seen = []

    class Watched(type(lists.cursor())):
        def execute(self, sql, params=None, **kw):
            if "found_as" in sql:
                seen.append(super().execute("SHOW enable_nestloop").fetchone()["enable_nestloop"])
            return super().execute(sql, params, **kw)

    lists.cursor_factory = Watched
    assert _found(lists, "disposition", q=q)
    assert seen == [nested_loops]
    # and the lookups of the rows' other names go by the index again
    assert lists.execute("SHOW enable_nestloop").fetchone()["enable_nestloop"] == "on"


def test_a_page_says_how_many_rows_the_filter_keeps_out_of_how_many(lists):
    page = queries.list_conflicts(lists, "disposition", limit=1, q="1836")
    assert [r["target"] for r in page["rows"]] == ["TOI-1836 c"]  # the dramatic one leads
    assert (page["total"], page["unfiltered_total"]) == (2, 6)
    after_the_end = queries.list_conflicts(lists, "disposition", limit=10, offset=40, q="1836")
    assert (after_the_end["rows"], after_the_end["total"], after_the_end["unfiltered_total"]) == (
        [], 2, 6)
    nothing = queries.list_conflicts(lists, "radius", q="1836")
    assert (nothing["rows"], nothing["total"], nothing["unfiltered_total"]) == ([], 0, 0)
    assert page["as_of"] == dt.datetime.now(dt.UTC).date().isoformat()


def test_a_list_of_an_empty_graph_has_no_day(graph):
    page = queries.list_conflicts(graph, "disposition")
    assert (page["rows"], page["total"], page["as_of"]) == ([], 0, None)


def test_dramatic_keeps_the_planets_another_catalog_calls_a_false_positive(lists):
    assert _found(lists, "disposition", dramatic=True) == {"TOI-1836 c": None}
    assert _found(lists, "disposition", dramatic=True, q="lp 714") == {}
    page = queries.list_conflicts(lists, "disposition", dramatic=True)
    assert page["unfiltered_total"] == 6
    assert page["total"] == queries.catalog_stats(lists)["conflicts"]["disposition_dramatic"]
    with pytest.raises(ValueError, match="dramatic"):
        queries.list_conflicts(lists, "teff", dramatic=True)


# --- periods ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("ps", "koi", "listed"), [
    (["10"], ["10.1"], False),  # 0.99% of the longer one
    (["10"], ["10.2"], True),
    (["9.9"], ["10"], False),  # exactly 1%: the rule says more than
    (["10", "10.2"], ["10"], True),
    (["1e1"], ["2e1"], True),
    # a list writes an unknown period as zero, and no orbit takes less than no time
    (["0"], ["10"], False),
    (["0.000"], ["10"], False),
    (["0e5"], ["10"], False),
    (["-10"], ["10"], False),
    (["0", "10"], ["10.05"], False),
    (["0", "-3", "10"], ["10.2"], True),
    # one source that contradicts itself is no disagreement between sources
    (["10", "20"], ["0"], False),
    (["0.45"], ["0.73"], True),
])
def test_periods_more_than_one_percent_apart_are_listed_and_a_zero_is_no_period(
    graph, ps, koi, listed
):
    plant = Plant(graph)
    planet = plant.planet(plant.host("K2-1"), "K2-1 b",
                          period_days=[("ps", *ps), ("koi", *koi)])
    page = queries.list_conflicts(graph, "period")
    assert page["total"] == len(page["rows"]) == int(listed)
    assert queries.catalog_stats(graph)["conflicts"]["period"] == page["total"]
    # the row's page says the same as the list, and still shows every claim, the zeros too
    dossier = queries.resolve_target(graph, planet)
    assert ("period_days" in dossier["conflict_attributes"]) is listed
    claims = next(a for a in dossier["attributes"] if a["attribute"] == "period_days")
    assert sorted(a["value"] for a in claims["assertions"]) == sorted(ps + koi)
    if listed:
        (row,) = page["rows"]
        counted = [float(v) for v in ps + koi if float(v) > 0]
        assert (row["attribute"], row["unit"]) == ("period_days", "days")
        assert (row["min"], row["max"]) == (min(counted), max(counted))
        assert {s["source"]: (s["min"], s["n"]) for s in row["by_source"]} == {
            name: (min(kept), len(kept))
            for name, said in (("ps", ps), ("koi", koi))
            if (kept := [float(v) for v in said if float(v) > 0])
        }


def test_the_solutions_of_one_paper_are_no_disagreement(graph):
    """NASA's table holds both of them and the composite picks one: two sources, one paper."""
    plant = Plant(graph)
    plant.paper = "Han et al. 2019"
    said = [("ps", "3140", "5480"), ("pscomppars", "5480")]
    planet = plant.planet(plant.host("OGLE-2018-BLG-0740L"), "OGLE-2018-BLG-0740L b",
                          period_days=said)

    def disputed():
        """In the list, on the planet's page and in the head of that page."""
        page = queries.resolve_target(graph, planet)
        head = queries.head_facts_for(graph, [planet])[planet]
        return (queries.list_conflicts(graph, "period")["total"] == 1,
                *("period_days" in facts["conflict_attributes"] for facts in (page, head)))

    assert disputed() == (False, False, False)
    # a second paper that gives one of the two is another opinion
    plant.paper = "Ryu et al. 2020"
    plant._owned("candidate_id", planet, {}, {"period_days": [("ps", "3140")]})
    assert disputed() == (True, True, True)


def test_a_temperature_or_a_radius_below_zero_is_not_the_period_rule_s_business(graph):
    plant = Plant(graph)
    plant.planet(plant.host("K2-1"), "K2-1 b", planet_radius_re=[("ps", "0"), ("koi", "2")])
    assert queries.list_conflicts(graph, "radius")["total"] == 1


@pytest.mark.parametrize(("periods", "times"), [
    (["21.05603", "1221.27097726164"], 58),  # HD 106315 c: two transits, 58 orbits apart
    (["10", "20.01", "80"], 8),  # every one of them a multiple of the shortest
    (["10", "10.05", "20"], 2),
    # HIP 41378 e: nobody knows, and three times 131 is 393 by accident
    (["131", "260", "369", "393"], None),
    (["10", "15"], None),
    (["10", "20.2"], None),  # 2.02 times is another orbit
    (["10", "10.2"], None),
])
def test_a_row_says_when_the_periods_are_whole_multiples(graph, periods, times):
    plant = Plant(graph)
    star = plant.host("K2-1")
    plant.planet(star, "K2-1 b", period_days=[("ps", *periods), ("pscomppars", periods[0])])
    (row,) = queries.list_conflicts(graph, "period")["rows"]
    assert row["times"] == times


def test_min_sigma_keeps_what_the_margins_do_not_explain(graph):
    """The three planets are equally far apart, and their papers not equally sure. One of them has
    no margins at all, and nobody can say of that one."""
    plant = Plant(graph)
    star = plant.host("K2-1")
    for letter, margin in (("b", "+-0.02"), ("c", "+-0.2"), ("d", "")):
        plant.planet(star, f"K2-1 {letter}", {"toi": f"{letter}.01"}, planet_radius_re=[
            ("ps", f"1.2{margin}"), ("koi", f"1.4{margin}")])

    page = queries.list_conflicts(graph, "radius")
    sigmas = {r["target"]: r["tension"] and r["tension"]["sigma"] for r in page["rows"]}
    assert sigmas == {"K2-1 b": 7.1, "K2-1 c": 0.7, "K2-1 d": None}
    for min_sigma, kept in ((0, "bcd"), (0.7, "bc"), (0.8, "b"), (7.1, "b"), (7.2, "")):
        assert _found(graph, "radius", min_sigma=min_sigma) == {f"K2-1 {n}": None for n in kept}
    sure = queries.list_conflicts(graph, "radius", min_sigma=3)
    assert (sure["total"], sure["unfiltered_total"]) == (1, 3)
    assert _found(graph, "radius", min_sigma=3, q="k2-1 c") == {}
    assert _found(graph, "radius", min_sigma=3, q="k2-1 b") == {"K2-1 b": None}
    with pytest.raises(ValueError, match="sigma"):
        queries.list_conflicts(graph, "disposition", min_sigma=3)

    assert _get("conflicts", type="radius", min_sigma=3).json()["total"] == 1
    (row,) = csv.DictReader(io.StringIO(
        _get("conflicts.csv", type="radius", min_sigma=3).text, newline=""))
    assert [row[k] for k in ("planet", "sigma", "sigma_low", "sigma_low_margin", "sigma_low_by",
                             "sigma_high", "sigma_high_margin", "sigma_high_by")] == [
        "K2-1 b", "7.1", "1.2", "0.02", "ps's paper 0", "1.4", "0.02", "koi's paper 0"]


def test_only_a_period_is_a_multiple(graph):
    plant = Plant(graph)
    plant.planet(plant.host("K2-1"), "K2-1 b", planet_radius_re=[("ps", "1"), ("koi", "2")])
    (row,) = queries.list_conflicts(graph, "radius")["rows"]
    assert row["times"] is None


# --- over HTTP ----------------------------------------------------------------------------------


def _get(path, **params):
    return client.get(f"/api/{path}", params=params)


def test_the_page_takes_the_filters(lists):
    body = _get("conflicts", q="1836", limit=1).json()
    assert ([r["target"] for r in body["rows"]], body["total"], body["unfiltered_total"]) == (
        ["TOI-1836 c"], 2, 6)
    assert _get("conflicts", dramatic="true").json()["total"] == 1
    assert _get("conflicts", type="teff", q="trappist-1e").json()["total"] == 1


@pytest.mark.parametrize("path", ["conflicts", "conflicts.csv"])
@pytest.mark.parametrize("params", [
    {"type": "mass"},
    # answered without the filter, it would pass for an answer with it
    {"type": "radius", "dramatic": "true"},
    {"min_sigma": "3"},
    {"type": "radius", "min_sigma": "-1"},
    {"type": "radius", "min_sigma": "nan"},
    {"type": "radius", "min_sigma": "inf"},
    {"q": "x" * 101},
])
def test_a_filter_the_list_does_not_have_is_refused(path, params):
    assert _get(path, **params).status_code == 422


def test_only_the_first_page_without_filters_comes_from_memory(graph, monkeypatch):
    """The home page and /conflicts ask for that one on every visit. A filtered list is computed
    for the visitor who asked, and must never be kept as everybody's first page."""
    asked = []

    def list_conflicts(db, ctype, limit, offset, **filters):
        asked.append((ctype, offset, filters))
        return {"rows": [], "total": len(asked)}

    monkeypatch.setattr(conflicts, "list_conflicts", list_conflicts)
    for params in ({}, {"q": ""}, {"q": "  "}, {"dramatic": "false"}, {"type": "disposition"}):
        assert _get("conflicts", **params).json()["total"] == 1, params
    assert asked == [("disposition", 0, {})]
    _get("conflicts", q=" 1836 ")
    _get("conflicts", dramatic="true")
    _get("conflicts", q="1836", dramatic="true", offset=40)
    assert asked[1:] == [
        ("disposition", 0, {"q": "1836"}), ("disposition", 0, {"dramatic": True}),
        ("disposition", 40, {"q": "1836", "dramatic": True})]
    assert _get("conflicts").json()["total"] == 1  # still the first answer


def test_the_file_holds_every_row_that_the_page_counts(graph):
    """More rows than any page can show, all of them in the file, in the page's order."""
    plant = Plant(graph)
    star = plant.host("K2-1", 42)
    graph.execute(
        "WITH planets AS (INSERT INTO candidate (star_id, canonical_name) "
        "  SELECT %s, 'K2-1 ' || n FROM generate_series(1, 230) n RETURNING candidate_id) "
        "INSERT INTO source_assertion (candidate_id, source_key, attribute, value, source, "
        "  observed_at, ingest_run_id) "
        "SELECT candidate_id, 'k', 'period_days', value, source, now(), %s FROM planets, "
        "  (VALUES ('ps', '10'), ('koi', '10.2')) said (source, value)", (star, plant.run))
    page = _get("conflicts", type="period", limit=200).json()
    answer = _get("conflicts.csv", type="period")
    rows = list(csv.DictReader(io.StringIO(answer.text, newline="")))
    assert page["total"] == len(rows) == 230
    assert [r["planet"] for r in rows[:200]] == [r["target"] for r in page["rows"]]
    assert {(r["host"], r["tic_id"], r["ps"], r["koi"]) for r in rows} == {
        ("K2-1", "42", "10", "10.2")}


def test_the_file_carries_the_filters_and_says_so_in_its_name(lists):
    answer = _get("conflicts.csv", q="toi 1836", dramatic="true")
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/csv; charset=utf-8"
    today = dt.datetime.now(dt.UTC).date().isoformat()
    assert answer.headers["content-disposition"] == (
        'attachment; filename="exodossier-disposition-conflicts-false-positive-vs-planet-toi-1836-'
        f'{today}-nasa-exoplanet-archive-and-exofop.csv"')
    (row,) = csv.DictReader(io.StringIO(answer.text, newline=""))
    assert (row["planet"], row["false_positive_vs_planet"], row["nea_toi"], row["ps"]) == (
        "TOI-1836 c", "true", "FALSE_POSITIVE", "CONFIRMED")
