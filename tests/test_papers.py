"""What new papers changed (api/papers.py). The rule on papers made up here, and the whole answer on
planted rows of NASA's table, inside a transaction that is rolled back."""

from decimal import Decimal

import pytest
from psycopg.rows import dict_row, tuple_row

from api import papers
from api.routers.papers import papers_cache
from api.routers.target import get_target
from identity import assertions, build, resolve
from tests.archive_rows import land, paper

CONFIRMED = "Published Confirmed"
SINCE = "2026-09-19"


def number(value, err=None, qualifier=None):
    err = err and Decimal(str(err))
    return {"value": Decimal(str(value)), "err_plus": err, "err_minus": err, "solutions": None,
            "qualifier": qualifier}


def said(ref, released, published=None, *, confirms=True, is_default=False, planet="Test-1 b",
         **numbers):
    """A paper on a planet, cited the way NASA's table does it."""
    names = {"radius": "planet_radius_re", "mass": "planet_mass_me", "period": "period_days"}
    month = published or released[:7]
    return papers.Paper(planet, paper(ref), released, False, month, month, confirms, is_default, 1,
                        {names[k]: v for k, v in numbers.items()})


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
        "candidate_id": 1, "name": "Test-1 b", "released": "2026-11-05", "corrected": False,
        "redated": None, "paper": "New et al. 2026", "paper_url": "https://ui.adsabs.harvard.edu/abs/x",
        "published": "2026-11", "attribute": "planet_mass_me", "value": 5.0,
        "err_plus": 3.5, "err_minus": 3.5, "solutions": None, "qualifier": None,
        "change_pct": -67.5, "sigma": 1.8,
        "before": {"value": 15.4, "err_plus": 4.4, "err_minus": 4.4, "solutions": None,
                   "paper": "Old et al. 2025", "paper_url": "https://ui.adsabs.harvard.edu/abs/x",
                   "published": "2025-08"}}]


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


def test_of_two_papers_of_one_month_the_later_one_in_the_archive_is_the_one_before():
    a = said("First et al. 2026", "2026-03-05", "2026-01", mass=number(12))
    b = said("Second et al. 2026", "2026-04-02", "2026-01", mass=number(13))
    new = said("New et al. 2026", "2026-11-05", mass=number(5))
    assert [row[2:4] for row in moved(a, b, new)] == [("Second et al. 2026", 13.0)]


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
    old = said("Old et al. 2020", "2020-01-02", mass=number(3, 1, "msini"))
    at_least = said("Minimum et al. 2026", "2026-10-01", mass=number(4, 1, "msini"))
    again = said("Again et al. 2026", "2026-11-05", mass=number(5, 1, "msini"))
    found = papers.news([old, at_least, again], SINCE)
    assert found["first"] == []
    assert [(r["paper"], r["before"]["paper"], r["qualifier"]) for r in found["changed"]] == [
        ("Again et al. 2026", "Minimum et al. 2026", "msini"),
        ("Minimum et al. 2026", "Old et al. 2020", "msini")]


def test_a_minimum_mass_of_a_planet_whose_mass_is_known_is_no_news():
    """gam Cep b has had a mass since 2018, and a paper of 2026 gives the least it can be."""
    before = said("Before et al. 2011", "2011-05-12", mass=number(588, 30, "msini"))
    again = said("Again et al. 2026", "2026-11-05", mass=number(515, 20, "msini"))
    assert papers.news([before, OLD, again], SINCE) == {"changed": [], "first": [], "new": []}


def test_the_first_mass_of_a_planet_of_which_only_the_least_was_known():
    """HD 65216 b went from "at least 412" to 709 in October 2026."""
    older = said("Older et al. 2013", "2013-05-12", mass=number(400, 30, "msini"))
    before = said("Before et al. 2019", "2019-05-12", mass=number(412, 20, "msini"))
    mass = said("Tilt et al. 2026", "2026-10-15", mass=number(709, 300))
    found = papers.news([older, before, mass], SINCE)
    assert found["changed"] == []
    assert [(r["paper"], r["value"], r["qualifier"], r["minimum"]) for r in found["first"]] == [
        ("Tilt et al. 2026", 709.0, None, {
            "value": 412.0, "err_plus": 20.0, "err_minus": 20.0, "solutions": None,
            "paper": "Before et al. 2019", "paper_url": "https://ui.adsabs.harvard.edu/abs/x",
            "published": "2019-05"})]
    # a planet that nobody had weighed has no such number
    assert [r["minimum"] for r in papers.news(
        [said("Bare et al. 2019", "2019-05-12", period=number(3)), mass], SINCE)["first"]] == [None]


def test_how_many_solutions_a_paper_gives():
    def of(*values):
        return papers.solutions(Decimal(v) for v in values)
    # KMT-2023-BLG-1118L b, as Li et al. 2026 have it
    assert of("66.74", "988.45", "76.28", "908.99") == {"n": 4, "low": 66.74, "high": 988.45}
    # closer than 1 % is the same number, as for a change
    assert of("5.43") is of("5.43", "5.43", "5.48") is None
    assert of("5.43", "5.49") == {"n": 2, "low": 5.43, "high": 5.49}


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
                             "solutions": None, "qualifier": None}})]
    # with the name of the other one
    assert [[p["paper"] for p in r["also"]] for r in found["new"]] == [["Beta et al. 2026"]]
    # a later paper finds a planet that is known by then
    assert moved(*listed) == [
        ("Gamma et al. 2026", "planet_mass_me", "Alpha et al. 2026", 5.0, 7.0, 40.0)]
    # and nothing at all without a paper that confirms it
    assert papers.news(listed[:1], "2024-01-01") == {"changed": [], "first": [], "new": []}


def test_a_planet_that_was_listed_by_another_paper_is_not_new():
    """The archive can take a paper out again, for the version that a journal printed."""
    printed = said("Printed et al. 2026", "2026-11-05", mass=number(5))
    assert len(papers.news([printed], SINCE)["new"]) == 1
    assert len(papers.news([printed], SINCE, {"Test-1 b": "2026-10-01"})["new"]) == 1
    # what the other one said of the planet is gone, so that there is nothing to compare with: the
    # numbers of the printed one are the first that this catalog has a paper for
    found = papers.news([printed], SINCE, {"Test-1 b": "2026-07-15"})
    assert found["changed"] == found["new"] == []
    assert [(r["paper"], r["value"]) for r in found["first"]] == [("Printed et al. 2026", 5.0)]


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
    """Each by its largest step, in the percent that its row shows."""
    def row(planet, change_pct, sigma):
        return {"candidate_id": planet, "change_pct": change_pct, "sigma": sigma}
    rows = [row(1, 10.0, 0.4), row(1, -66.7, 3.0), row(2, 180.0, None), row(3, -2.0, 2.9),
            row(4, 100.0, 1.0), row(5, 50.0, 7.1), row(6, 20.0, 0.0)]
    short = papers.in_short({"as_of": "2026-12-17", "since": SINCE, "changed": rows,
                             "first": [{}, {}], "new": [{}, {}, {}]})
    assert short.pop("largest") == [rows[2], rows[4], rows[1], rows[5]]
    assert short == {"as_of": "2026-12-17", "since": SINCE, "changed": 7, "changed_planets": 6,
                     "unexplained": 2, "first": 2, "new": 3}
    assert papers.in_short(papers.no_papers()) == {
        "as_of": None, "since": None, "changed": 0, "changed_planets": 0, "unexplained": 0,
        "first": 0, "new": 0, "largest": []}


def test_a_planet_has_its_part_of_the_lists():
    mine, other = {"name": "Test-1 b"}, {"name": "Test-1 c"}
    lists = {"as_of": "2026-12-17", "since": SINCE, "changed": [mine, other], "first": [],
             "new": [other]}
    assert papers.of_planet(lists, "Test-1 b") == {**lists, "changed": [mine], "new": []}
    assert papers.of_planet(lists, "Test-2 b") is None
    assert papers.of_planet(papers.no_papers(), "Test-1 b") is None


HOST = {"hostname": "Test-1", "tic_id": "TIC 990000001", "ra": "10", "dec": "20"}
PLANET = {**HOST, "pl_name": "Test-1 b", "soltype": CONFIRMED, "pl_orbper": "8.27"}


@pytest.fixture
def lists(empty_catalog):
    """The answer for planted rows of the archive's per-publication table. ``copies`` are the pulls
    of earlier days that are still kept."""
    def pull(day, *rows):
        run = land(empty_catalog, "ps", *rows)
        empty_catalog.execute(
            "UPDATE ingest_run SET finished_at = %s WHERE ingest_run_id = %s", (day, run))

    def ask(*rows, copies=(), day="2026-12-22"):
        for earlier, known in dict(copies).items():
            pull(earlier, *known)
        pull(day, *rows)
        build.build(empty_catalog)
        assertions.extract(empty_catalog)
        resolve.resolve(empty_catalog)
        empty_catalog.row_factory = dict_row  # as the API's connections have it
        return papers.latest_papers(empty_catalog)
    ask.pull = pull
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
        # of this one only limits are known
        {**PLANET, "pl_name": "Test-1 d", "pl_orbper": "5300", "pl_orbperlim": "-1",
         "pl_refname": paper("New et al. 2026"), "releasedate": "2026-11-05",
         "pl_pubdate": "2026-07"},
    )
    assert (got["as_of"], got["since"]) == ("2026-12-10", "2026-09-12")
    assert [(r["preferred_id"], r["attribute"], r["before"]["value"], r["value"], r["sigma"],
             r["released"]) for r in got["changed"]] == [
        ("Test-1 b", "planet_mass_me", 15.4, 5.0, 1.8, "2026-11-05")]
    assert [(r["name"], r["attribute"], r["value"], r["paper"]) for r in got["first"]] == [
        ("Test-1 b", "planet_radius_re", 3.1, "New et al. 2026")]
    assert [r["solutions"] for r in got["changed"]] == [{"n": 2, "low": 5.0, "high": 6.0}]
    assert [(r["name"], r["numbers"]) for r in got["new"]] == [
        ("Test-1 c", {"period_days": {"value": 31.5, "err_plus": 0.5, "err_minus": None,
                                      "solutions": None, "qualifier": None}}),
        ("Test-1 d", {})]


def with_date(row, ref, released, published="2022-10", **more):
    return {**row, "pl_refname": paper(ref), "releasedate": released, "pl_pubdate": published,
            **more}


@pytest.mark.db
def test_a_corrected_entry_keeps_its_day_by_the_copies_that_are_kept(lists):
    """NASA gives an entry that it corrects a new date. HD 114082 b, of 2022, has carried one of
    September 2026 since, and would have been a new planet; TOI-4499 b joined on October 8 and
    carries December 3."""
    known = {**PLANET, "pl_rade": "11"}
    joined = {**PLANET, "pl_name": "Test-1 c", "pl_orbper": "31.5"}
    old = with_date(known, "Known et al. 2022", "")  # the pulls of that time had no dates
    got = lists(
        with_date(known, "Known et al. 2022", "2026-11-05", pl_rade="11.2"),
        with_date(known, "New et al. 2026", "2026-11-12", "2026-08", pl_rade="12"),
        with_date(joined, "Joined et al. 2026", "2026-12-03", "2026-08"),
        copies={"2026-07-15": [old], "2026-10-01": [old],
                "2026-11-01": [old, with_date(joined, "Joined et al. 2026", "")]})
    # neither paper is news: only the new one is, beside the old one
    assert [(r["name"], r["before"]["paper"], r["value"], r["released"], r["corrected"])
            for r in got["changed"]] == [
        ("Test-1 b", "Known et al. 2022", 12.0, "2026-11-12", False)]
    assert got["first"] == []
    # it was there by the first copy that has it: the day itself is gone with the old date
    assert [(r["name"], r["released"], r["corrected"], r["redated"]) for r in got["new"]] == [
        ("Test-1 c", "2026-11-01", True, "2026-12-03")]
    assert [r["redated"] for r in got["changed"]] == [None]


@pytest.mark.db
def test_a_copy_that_has_the_first_date_still_knows_the_day(lists):
    row = {**PLANET, "pl_rade": "2"}
    got = lists(with_date(row, "Joined et al. 2026", "2026-12-03"),
                copies={"2026-11-01": [with_date(row, "Joined et al. 2026", "2026-10-08")]})
    assert [(r["released"], r["corrected"], r["redated"]) for r in got["new"]] == [
        ("2026-10-08", False, "2026-12-03")]


@pytest.mark.db
def test_a_paper_is_of_a_month_or_of_a_year(lists):
    """NASA gives some papers of 2014 to 2018 a day as well, and a few no month but 00."""
    b, c = ({**PLANET, "pl_name": name} for name in ("Test-1 b", "Test-1 c"))
    got = lists(
        with_date(b, "Old et al. 2018", "2018-08-16", "2018-08-16 00:00", pl_rade="2"),
        with_date(b, "New et al. 2018", "2026-12-03", "2018-08", pl_rade="3"),
        with_date(c, "Old et al. 2008", "2014-05-14", "2008-00", pl_rade="2"),
        with_date(c, "New et al. 2026", "2026-12-03", "2026-11", pl_rade="3"))
    assert [(r["name"], r["before"]["published"], r["published"]) for r in got["changed"]] == [
        ("Test-1 b", "2018-08", "2018-08"), ("Test-1 c", "2008", "2026-11")]


def cited(ref, released, link, **more):
    """An entry whose paper is at ``link``, which is what NASA replaces."""
    row = with_date({**PLANET, "pl_rade": "2"}, ref, released, **more)
    return {**row, "pl_refname": row["pl_refname"].replace("/abs/x", f"/abs/{link}")}


@pytest.mark.db
def test_a_preprint_that_is_printed_is_the_same_paper(lists):
    """NASA then gives the entry another link, at times the next year, and may date it anew. More
    than half of the references that are three months old are preprints."""
    of_c = {"pl_name": "Test-1 c", "pl_orbper": "31.5"}
    old = cited("Known et al. 2022", "2022-10-06", "old", pl_rade="3")
    preprint = cited("Moved et al. 2025", "2026-03-19", "2025arXiv2512", pl_rade="2.5")
    debut = cited("Debut et al. 2026", "2026-09-03", "2026arXiv2608", **of_c)
    printed = [old, cited("Moved et al. 2026", "2026-12-17", "2026A&A", pl_rade="2.5"),
               cited("Debut et al. 2026", "2026-12-17", "2026AJ", **of_c),
               cited("New et al. 2026", "2026-12-10", "new", pl_rade="2")]
    got = lists(*printed, copies={"2026-10-01": [old, preprint, debut]})
    assert [(r["paper"], r["before"]["paper"]) for r in got["changed"]] == [
        ("New et al. 2026", "Moved et al. 2026")]
    # its planet joined on the day that the copy has, before the three months
    assert got["first"] == got["new"] == []


@pytest.mark.db
@pytest.mark.parametrize("link", ["2026AJ", "2026arXiv2608"])
def test_a_step_stays_when_the_paper_before_it_is_printed(lists, link):
    """The month of a preprint becomes that of the journal, which can be later than the month of
    the paper that is set beside it. The step had been on the page, and was gone without a word."""
    before = cited("Before et al. 2026", "2026-09-03", "2026arXiv2608", published="2026-08",
                   pl_rade="3")
    step = cited("New et al. 2026", "2026-11-05", "new", published="2026-10", pl_rade="2")
    printed = cited("Before et al. 2026", "2026-09-03", link, published="2026-12", pl_rade="3")
    got = lists(printed, step, copies={"2026-10-01": [before], "2026-12-01": [before, step]})
    assert [(r["paper"], r["before"]["paper"], r["before"]["published"])
            for r in got["changed"]] == [("New et al. 2026", "Before et al. 2026", "2026-12")]


KNOWN = cited("Known et al. 2022", "2022-10-06", "old", pl_rade="3")
ONE = cited("Twin et al. 2026", "2026-03-19", "one", pl_rade="2.5")
TWO = cited("Twin et al. 2026", "2026-12-17", "two")


@pytest.mark.db
@pytest.mark.parametrize("now, copies", [
    ([KNOWN, ONE, TWO], {"2026-10-01": [KNOWN, ONE]}),
    ([KNOWN, TWO], {"2026-10-01": [KNOWN, ONE], "2026-12-18": [KNOWN, ONE, TWO]}),
])
def test_another_paper_of_the_same_authors_is_news(lists, now, copies):
    """One that came while the earlier one was still there."""
    assert [(r["value"], r["released"]) for r in lists(*now, copies=copies)["changed"]] == [
        (2.0, "2026-12-17")]


@pytest.mark.db
def test_the_planets_own_page_says_what_new_papers_changed(lists, empty_catalog):
    row = {**PLANET, "pl_rade": "2"}
    got = lists(with_date(row, "Old et al. 2022", "2022-11-05"),
                with_date(row, "New et al. 2026", "2026-12-03", "2026-08", pl_rade="3"),
                with_date({**row, "pl_name": "Test-1 c"}, "Old et al. 2022", "2022-11-05"))
    papers_cache.reset()
    try:
        # the page does not wait for the list, which the start of the process computes
        assert get_target("Test-1 b", empty_catalog)["new_papers"] is None
        papers_cache.get(lambda: got)
        assert get_target("Test-1 b", empty_catalog)["new_papers"] == got
        assert got["changed"] and get_target("Test-1 c", empty_catalog)["new_papers"] is None
    finally:
        papers_cache.reset()


@pytest.mark.db
def test_a_pull_that_the_graph_does_not_have_yet_is_not_read(lists, empty_catalog):
    """Its papers have no numbers here until the graph is built from it."""
    row = {**PLANET, "pl_rade": "2"}
    got = lists(with_date(row, "Joined et al. 2026", "2026-12-03"))
    empty_catalog.row_factory = tuple_row
    lists.pull("2026-12-23", with_date(row, "Joined et al. 2026", "2026-12-03"),
               with_date(row, "Later et al. 2026", "2026-12-17", pl_rade="3"))
    empty_catalog.row_factory = dict_row
    assert papers.latest_papers(empty_catalog) == got
    assert got["as_of"] == "2026-12-03"


@pytest.mark.db
def test_a_pull_without_the_days_of_release_has_no_news(lists):
    """The pulls of before 2026-12-22 did not ask for them, and the graph is there all the same."""
    assert lists({**PLANET, "pl_refname": paper("Old et al. 2025"), "pl_rade": "3.4"}) == {
        "as_of": None, "since": None, "changed": [], "first": [], "new": []}
