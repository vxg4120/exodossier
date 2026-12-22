"""What new papers changed (api/papers.py). The rule on papers made up here, and the whole answer on
planted rows of NASA's table, inside a transaction that is rolled back."""

from decimal import Decimal

import pytest
from psycopg.rows import dict_row

from api import papers
from identity import assertions, build, resolve
from tests.archive_rows import land, paper

CONFIRMED = "Published Confirmed"
SINCE = "2026-09-19"


def number(value, err=None, qualifier=None):
    err = err and Decimal(str(err))
    return {"value": Decimal(str(value)), "err_plus": err, "err_minus": err, "qualifier": qualifier}


def said(ref, released, published=None, *, confirms=True, is_default=False, planet="Test-1 b",
         **numbers):
    """A paper on a planet, cited the way NASA's table does it."""
    names = {"radius": "planet_radius_re", "mass": "planet_mass_me", "period": "period_days"}
    return papers.Paper(planet, paper(ref), released, published or released[:7], confirms,
                        is_default, 1, {names[k]: v for k, v in numbers.items()})


OLD = said("Old et al. 2025", "2025-08-14", radius=number(3.4, 0.1), mass=number(15.4, 4.4))


def moved(*listed, since=SINCE):
    return [(r["paper"], r["attribute"], r["before"]["paper"], r["before"]["value"], r["value"],
             r["change_pct"]) for r in papers.news(listed, since)["changed"]]


def test_a_number_is_set_beside_the_one_the_planet_had():
    new = said("New et al. 2026", "2026-11-05", radius=number(3.42, 0.1), mass=number(5, 3.5))
    found = papers.news([new, OLD], SINCE)
    assert found["first"] == found["new"] == []
    # the radius moved by less than 1 %
    assert found["changed"] == [{
        "candidate_id": 1, "name": "Test-1 b", "released": "2026-11-05",
        "paper": "New et al. 2026", "paper_url": "https://ui.adsabs.harvard.edu/abs/x",
        "published": "2026-11", "attribute": "planet_mass_me", "value": 5.0,
        "err_plus": 3.5, "err_minus": 3.5, "qualifier": None, "change_pct": -67.5, "sigma": 1.8,
        "before": {"value": 15.4, "err_plus": 4.4, "err_minus": 4.4, "paper": "Old et al. 2025",
                   "paper_url": "https://ui.adsabs.harvard.edu/abs/x", "published": "2025-08"}}]


def test_a_number_without_a_margin_on_either_side_has_no_sigma():
    bare = said("Bare et al. 2026", "2026-11-05", mass=number(5))
    assert [r["sigma"] for r in papers.news([OLD, bare], SINCE)["changed"]] == [None]


def test_what_was_released_before_is_no_news():
    assert moved(OLD, said("New et al. 2026", "2026-09-18", mass=number(5))) == []
    assert moved(OLD, said("New et al. 2026", "2026-09-19", mass=number(5))) != []


def test_the_number_before_is_the_one_of_the_latest_paper_that_gives_it():
    """Not of the paper that the archive took in last: it catches up on old ones."""
    late = said("Late et al. 2019", "2026-03-05", "2019-02", mass=number(12))
    silent = said("Silent et al. 2026", "2026-07-02", radius=number(3.4))
    new = said("New et al. 2026", "2026-11-05", mass=number(5))
    assert moved(OLD, late, silent, new) == [
        ("New et al. 2026", "planet_mass_me", "Old et al. 2025", 15.4, 5.0, -67.5)]


def test_an_old_paper_that_the_archive_catches_up_on_is_no_news():
    late = said("Late et al. 2019", "2026-11-05", "2019-02", mass=number(12), period=number(8.3))
    found = papers.news([OLD, late], SINCE)
    assert found["changed"] == []
    # but a number that nobody gave is one that the catalog did not have
    assert [(r["paper"], r["attribute"], r["value"]) for r in found["first"]] == [
        ("Late et al. 2019", "period_days", 8.3)]


def test_two_papers_of_one_day_follow_each_other():
    """The archive took in two papers on HATS-46 b on one Thursday, and the second repeats the
    numbers of the first: that is one change."""
    a = said("Author & Author 2021", "2026-09-25", "2021-03", radius=number(10.66))
    b = said("Repeat et al. 2023", "2026-09-25", "2023-09", radius=number(10.66))
    old = said("Old et al. 2018", "2018-05-10", radius=number(10.12))
    assert moved(old, b, a) == [
        ("Author & Author 2021", "planet_radius_re", "Old et al. 2018", 10.12, 10.66, 5.3)]


def test_a_minimum_mass_is_compared_to_a_minimum_mass():
    at_least = said("Minimum et al. 2026", "2026-10-01", mass=number(4, 1, "msini"))
    again = said("Again et al. 2026", "2026-11-05", mass=number(5, 1, "msini"))
    found = papers.news([OLD, at_least, again], SINCE)
    # and the first minimum mass is not the planet's first mass
    assert found["first"] == []
    assert [(r["paper"], r["before"]["paper"], r["qualifier"]) for r in found["changed"]] == [
        ("Again et al. 2026", "Minimum et al. 2026", "msini")]


def test_a_new_planet_is_listed_once_with_the_numbers_nasa_shows():
    """TOI-789 b came with two papers on one day. What a paper said of the candidate before does not
    make it a known planet."""
    listed = [
        said("Hint et al. 2024", "2024-05-02", confirms=False, mass=number(9)),
        said("Alpha et al. 2026", "2026-10-15", "2026-06", is_default=True, mass=number(5)),
        said("Beta et al. 2026", "2026-10-15", "2026-08", mass=number(6, None, "msini")),
        said("Gamma et al. 2026", "2026-12-03", mass=number(7))]
    found = papers.news(listed, SINCE)
    assert [(r["paper"], r["released"], r["numbers"]) for r in found["new"]] == [
        ("Alpha et al. 2026", "2026-10-15",
         {"planet_mass_me": {"value": 5.0, "err_plus": None, "err_minus": None,
                             "qualifier": None}})]
    # a later paper finds a planet that is known by then
    assert moved(*listed) == [
        ("Gamma et al. 2026", "planet_mass_me", "Alpha et al. 2026", 5.0, 7.0, 40.0)]
    # and nothing at all without a paper that confirms it
    assert papers.news(listed[:1], "2024-01-01") == {"changed": [], "first": [], "new": []}


def test_the_newest_stand_first_and_a_day_is_in_order_of_its_papers():
    nov, dec = "2026-11-05", "2026-12-03"
    new = [said(ref, day, planet=name, mass=number(1)) for name, ref, day in (
        ("Test-3 b", "B 2026", nov), ("Test-2 b", "B 2026", nov), ("Test-1 b", "Z 2026", dec),
        ("Test-4 b", "A 2026", nov))]
    known = [said("Old 2020", "2020-01-02", planet=p.planet, period=number(1)) for p in new]
    assert [(r["paper"], r["name"]) for r in papers.news(known + new, SINCE)["first"]] == [
        ("Z 2026", "Test-1 b"), ("A 2026", "Test-4 b"), ("B 2026", "Test-2 b"),
        ("B 2026", "Test-3 b")]


def test_in_short_it_names_the_planets_that_moved_the_most():
    """Each by its largest step, and a step down to a third counts like one up to three times."""
    def row(planet, before, now, sigma):
        return {"candidate_id": planet, "value": now, "before": {"value": before}, "sigma": sigma}
    rows = [row(1, 10, 11, 0.4), row(1, 15, 5, 3.0), row(2, 5, 14, None), row(3, 100, 98, 2.9),
            row(4, 1, 2, 1.0), row(5, 1, 1.5, 7.1), row(6, 1, 1.2, 0.0)]
    short = papers.in_short({"as_of": "2026-12-17", "since": SINCE, "changed": rows,
                             "first": [{}, {}], "new": [{}, {}, {}]})
    assert short.pop("largest") == [rows[1], rows[2], rows[4], rows[5]]
    assert short == {"as_of": "2026-12-17", "since": SINCE, "changed": 7, "changed_planets": 6,
                     "unexplained": 2, "first": 2, "new": 3}
    assert papers.in_short(papers.no_papers()) == {
        "as_of": None, "since": None, "changed": 0, "changed_planets": 0, "unexplained": 0,
        "first": 0, "new": 0, "largest": []}


HOST = {"hostname": "Test-1", "tic_id": "TIC 990000001", "ra": "10", "dec": "20"}
PLANET = {**HOST, "pl_name": "Test-1 b", "soltype": CONFIRMED, "pl_orbper": "8.27"}


@pytest.fixture
def lists(empty_catalog):
    """The answer for planted rows of the archive's per-publication table."""
    def ask(*rows):
        land(empty_catalog, "ps", *rows)
        build.build(empty_catalog)
        assertions.extract(empty_catalog)
        resolve.resolve(empty_catalog)
        empty_catalog.row_factory = dict_row  # as the API's connections have it
        return papers.latest_papers(empty_catalog)
    return ask


@pytest.mark.db
def test_the_answer_comes_from_the_newest_pull_of_nasas_table(lists):
    got = lists(
        {**PLANET, "pl_refname": paper("Old et al. 2025"), "releasedate": "2025-08-14",
         "pl_pubdate": "2025-06", "pl_bmasse": "15.4", "pl_bmasseerr1": "4.4",
         "pl_bmasseerr2": "-4.4", "pl_bmassprov": "Mass"},
        # two sets of values out of one paper: the default one speaks for it, and the archive had
        # the paper on the first of the two days
        {**PLANET, "pl_refname": paper("New et al. 2026"), "releasedate": "2026-11-05",
         "pl_pubdate": "2026-07", "pl_bmasse": "5.0", "pl_bmasseerr1": "3.5",
         "pl_bmasseerr2": "-3.5", "pl_bmassprov": "Mass", "pl_rade": "3.1", "default_flag": "1"},
        {**PLANET, "pl_refname": paper("New et al. 2026"), "releasedate": "2026-11-12",
         "pl_pubdate": "2026-07", "pl_bmasse": "6.0", "pl_bmassprov": "Mass"},
        # a limit is no number, and what NASA's own table says of a candidate is no paper
        {**PLANET, "pl_refname": paper("Limit et al. 2026"), "releasedate": "2026-12-10",
         "pl_pubdate": "2026-11", "pl_bmasse": "9.0", "pl_bmasselim": "1", "pl_bmassprov": "Mass"},
        {**PLANET, "pl_refname": paper("TICv8"), "releasedate": "2026-12-12", "pl_rade": "2.2",
         "soltype": "TESS Project Candidate"},
        {**PLANET, "pl_name": "Test-1 c", "pl_orbper": "31.5", "pl_orbpererr1": "0.5",
         "pl_refname": paper("New et al. 2026"), "releasedate": "2026-11-05",
         "pl_pubdate": "2026-07"},
    )
    assert (got["as_of"], got["since"]) == ("2026-12-10", "2026-09-12")
    assert [(r["preferred_id"], r["attribute"], r["before"]["value"], r["value"], r["sigma"],
             r["released"]) for r in got["changed"]] == [
        ("Test-1 b", "planet_mass_me", 15.4, 5.0, 1.8, "2026-11-05")]
    assert [(r["name"], r["attribute"], r["value"], r["paper"]) for r in got["first"]] == [
        ("Test-1 b", "planet_radius_re", 3.1, "New et al. 2026")]
    assert [(r["name"], r["numbers"]) for r in got["new"]] == [("Test-1 c", {
        "period_days": {"value": 31.5, "err_plus": 0.5, "err_minus": None, "qualifier": None}})]


@pytest.mark.db
def test_a_pull_without_the_days_of_release_has_no_news(lists):
    """The pulls of before 2026-12-22 did not ask for them, and the graph is there all the same."""
    assert lists({**PLANET, "pl_refname": paper("Old et al. 2025"), "pl_rade": "3.4"}) == {
        "as_of": None, "since": None, "changed": [], "first": [], "new": []}
