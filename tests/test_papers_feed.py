"""The feed of what new papers changed (api/papers_feed.py, GET /papers.xml).

No database: it is written from an answer of GET /api/papers. Here that is the example answer of the
web app, which is one of 2026-12-22, and rows made up."""

import json
import re
import warnings
from html import unescape
from pathlib import Path
from xml.etree import ElementTree as ET

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import papers_feed  # noqa: E402
from api.main import app  # noqa: E402
from api.papers import KINDS, no_papers  # noqa: E402
from api.routers import papers as route  # noqa: E402
from api.seo import site_origin  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")

ROOT = Path(__file__).resolve().parent.parent
PAPERS = json.loads((ROOT / "web/src/api/fixtures/papers.json").read_text(encoding="utf-8"))
ORIGIN = "https://x.example"
ATOM = "{http://www.w3.org/2005/Atom}"


def read(papers, origin=ORIGIN):
    return ET.fromstring(papers_feed.render(papers, origin))


def entries(papers):
    return {e.findtext(f"{ATOM}id").rsplit("/", 1)[1]: e for e in read(papers).iter(f"{ATOM}entry")}


def one_day(**lists):
    """The entry of an answer whose rows are all of one day."""
    (entry,) = entries({**no_papers(), **lists}).values()
    return entry


def lines(**lists):
    """What a reader sees of it, without the links and the heading."""
    listed = one_day(**lists).findtext(f"{ATOM}content").partition("<ul>\n")[2]
    return unescape(re.sub(r"<[^>]+>", "", listed)).strip().split("\n")


# ---- the numbers, as web/src/lib/format.ts and margins.ts print them -----------------------------


@pytest.mark.parametrize(("value", "printed"), [
    (123.1, "123.1"), (4.3709362, "4.371"), (9.99961, "10"), (3178.28407, "3,178"),
    (28000.0, "28,000"), (402123.46, "402,123.5"), (0.0123456, "0.01235"), (0.00012345, "1.23e-4"),
    (7.3e9, "7.30e+9"),
])
def test_a_number_has_four_digits(value, printed):
    assert papers_feed.number(value) == printed


@pytest.mark.parametrize(("value", "up", "down", "printed"), [
    (1.07, 0.11, 0.11, " ± 0.11"), (1.07, 0.1149, 0.1051, " ± 0.11"),
    (3178.28, 317.8, 317.8, " ± 320"),
    (1.07, 0.12, 0.09, " +0.12 −0.09"), (1.07, 0.12, None, " +0.12"), (1.07, None, 0.12, " −0.12"),
    (1.07, None, None, ""), (1.07, 0.0, 0.0, ""),
    # it would claim more than the four digits beside it say
    (21.0596, 0.000054, 0.000054, ""), (21.06, 0.005, 0.0001, " +0.005 −0.0001"),
])
def test_a_margin_has_two_digits_and_stands_where_it_says_something(value, up, down, printed):
    assert papers_feed.margin(value, up, down) == printed


# ---- the feed ------------------------------------------------------------------------------------


def test_there_is_an_entry_for_each_day_with_news_the_newest_first():
    days = sorted({row["released"] for kind in KINDS for row in PAPERS[kind]}, reverse=True)
    found = entries(PAPERS)
    assert list(found) == days and days[0] == PAPERS["as_of"]
    assert [e.findtext(f"{ATOM}updated")[:10] for e in found.values()] == days
    assert found["2026-11-05"].findtext(f"{ATOM}title") == (
        "New in NASA's archive on November 5, 2026: "
        "18 changed numbers, 4 first numbers and 13 new planets")
    # every row is in the entry of its day, and nowhere else
    for day, entry in found.items():
        rows = [row["name"] for kind in KINDS for row in PAPERS[kind] if row["released"] == day]
        text = entry.findtext(f"{ATOM}content")
        assert [unescape(n) for n in re.findall(r"<li><a [^>]+>([^<]+)</a>: ", text)] == rows


def test_a_first_number_is_the_first_in_the_archive():
    """HIP 67522 b's mass was measured in 2024, by a paper that the archive does not have."""
    text = entries(PAPERS)["2026-11-05"].findtext(f"{ATOM}content")
    said = "<h3>First numbers in the archive</h3>\n<p>Some may be new only to the archive: "
    assert text.count(said) == 1 == text.count("only to the archive")


def test_the_feed_has_what_a_reader_needs_of_it():
    feed = read(PAPERS)
    assert feed.findtext(f"{ATOM}updated") == f"{PAPERS["as_of"]}T00:00:00Z"
    assert feed.findtext(f"{ATOM}author/{ATOM}name") == "ExoDossier"
    assert {link.get("rel"): link.get("href") for link in feed.findall(f"{ATOM}link")} == {
        "self": f"{ORIGIN}/papers.xml", "alternate": f"{ORIGIN}/papers"}
    for element in (feed, *feed.iter(f"{ATOM}entry")):
        assert all(element.findtext(f"{ATOM}{tag}") for tag in ("id", "title", "updated"))
    assert {e.find(f"{ATOM}content").get("type") for e in feed.iter(f"{ATOM}entry")} == {"html"}


def test_an_entry_leads_to_the_list_that_has_something():
    to = {day: e.find(f"{ATOM}link").get("href") for day, e in entries(PAPERS).items()}
    assert to["2026-11-05"] == f"{ORIGIN}/papers?tab=changed"
    assert to["2026-12-17"] == f"{ORIGIN}/papers?tab=new"


def test_nobody_gets_an_entry_twice_when_the_site_moves():
    ids = [[e.text for e in read(PAPERS, origin).iter(f"{ATOM}id")]
           for origin in (ORIGIN, "https://another.example")]
    assert ids[0] == ids[1] and len(set(ids[0])) == len(ids[0])
    # a reader knows them by heart: with any other date in here everybody gets everything again
    assert ids[0][:2] == [f"tag:vibcreates.com,2026-12-23:exodossier/papers{day}"
                          for day in ("", "/2026-12-17")]


def test_before_the_first_papers_it_is_a_feed_without_an_entry():
    feed = read(no_papers())
    assert feed.find(f"{ATOM}entry") is None
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT00:00:00Z", feed.findtext(f"{ATOM}updated"))


# ---- its lines -----------------------------------------------------------------------------------


def cited(paper, published="2026-11", value=5.0, err=None, solutions=None):
    return {"paper": paper, "paper_url": "https://ads.example/?a=1&b=2", "published": published,
            "value": value, "err_plus": err, "err_minus": err, "solutions": solutions}


def row(paper="New et al. 2026", attribute="planet_mass_me", qualifier=None, **more):
    said = {k: more.pop(k) for k in ("published", "value", "err", "solutions") if k in more}
    return {"candidate_id": 1, "name": "Test-1 b", "preferred_id": "Test-1 b",
            "released": "2026-11-05", "corrected": False, "redated": None, "attribute": attribute,
            "qualifier": qualifier, **cited(paper, **said), **more}


def test_a_step_names_both_papers_and_how_far_apart_they_are():
    step = row(err=3.5, before=cited("Old et al. 2025", "2025-08", 15.4, 4.4),
               change_pct=-67.53, sigma=1.8)
    told = ("Test-1 b: mass 5 ± 3.5 Earth masses (New et al. 2026), "
            "before 15.4 ± 4.4 (Old et al. 2025): ")
    assert lines(changed=[
        step, {**step, "change_pct": 1183.333, "sigma": 120.0}, {**step, "sigma": None},
    ]) == [told + "−67.5%, 1.8σ apart", told + "+1,183.3%, more than 100σ apart", told + "−67.5%"]


def test_two_papers_of_one_name_have_their_months():
    new = row("Dalal et al. 2024", published="2024-11", value=5.43, qualifier="msini",
              before=cited("Dalal et al. 2024", "2024-07", 4.88, 0.21), change_pct=11.3, sigma=1.5)
    assert lines(changed=[new]) == [
        "Test-1 b: minimum mass 5.43 Earth masses (Dalal et al. 2024, November), "
        "before 4.88 ± 0.21 (Dalal et al. 2024, July): +11.3%, 1.5σ apart"]


def test_a_paper_of_which_only_the_year_is_known_has_no_month():
    """NASA has 2008-00 for a few, and the answer the year alone."""
    new = row("Dalal et al. 2024", published="2024-11", value=5.43,
              before=cited("Dalal et al. 2024", "2024", 4.88), change_pct=11.3, sigma=None)
    assert lines(changed=[new]) == [
        "Test-1 b: mass 5.43 Earth masses (Dalal et al. 2024, November), "
        "before 4.88 (Dalal et al. 2024): +11.3%"]


def test_a_paper_with_several_solutions_says_so():
    several = {"n": 4, "low": 66.74396547, "high": 988.44634577}
    assert lines(first=[row(value=66.74396547, solutions=several, minimum=None)]) == [
        "Test-1 b: mass 66.74 Earth masses, one of 4 solutions from 66.74 to 988.4 "
        "(New et al. 2026)"]


def test_the_first_mass_stands_beside_the_minimum_that_was_known():
    least = cited("Before et al. 2019", "2019-05", 412.0, 20.0)
    assert lines(first=[row(value=709.0, err=300.0, minimum=least)]) == [
        "Test-1 b: mass 709 ± 300 Earth masses (New et al. 2026); "
        "before, only a minimum: 412 ± 20 (Before et al. 2019)"]


def test_a_new_planet_has_its_numbers_and_all_the_papers_of_its_day():
    numbers = {"period_days": {**cited("", value=3.1415926, err=0.0000012), "qualifier": None},
               "planet_mass_me": {**cited("", value=11.1, err=2.7), "qualifier": "msini"}}
    planet = row(numbers=numbers, also=[cited("Other et al. 2026"), cited("Third et al. 2026")])
    bare = row(numbers={}, also=[])
    assert lines(new=[planet, bare]) == [
        "Test-1 b: minimum mass 11.1 ± 2.7 Earth masses; orbital period 3.142 days "
        "(New et al. 2026, Other et al. 2026 and Third et al. 2026)",
        "Test-1 b: New et al. 2026"]


def test_one_of_a_kind_is_not_called_many():
    assert one_day(first=[row(minimum=None)]).findtext(f"{ATOM}title") == (
        "New in NASA's archive on November 5, 2026: 1 first number")


def test_a_day_that_is_only_that_of_a_copy_is_no_day_of_release():
    """NASA has given these entries a new day since, and the first one is lost (api/papers.py)."""
    there_by, that_day = (row(minimum=None, corrected=corrected) for corrected in (True, False))
    for rows, word in (([there_by, there_by], "by"), ([there_by, that_day], "on")):
        assert one_day(first=rows).findtext(f"{ATOM}title") == (
            f"New in NASA's archive {word} November 5, 2026: 2 first numbers")


def test_names_and_addresses_cannot_break_the_page_they_end_up_in():
    odd = {**row("<b>A&B</b> 2026", minimum=None), "name": "Teegarden's <Star> b",
           "preferred_id": "Teegarden's <Star> b"}
    assert one_day(first=[odd]).findtext(f"{ATOM}content").split("\n")[3] == (
        f"<li><a href=\"{ORIGIN}/target/Teegarden&#x27;s%20%3CStar%3E%20b\">"
        "Teegarden&#x27;s &lt;Star&gt; b</a>: mass 5 Earth masses "
        "(<a href=\"https://ads.example/?a=1&amp;b=2\">&lt;b&gt;A&amp;B&lt;/b&gt; 2026</a>)</li>")


def test_a_planet_without_an_address_that_lasts_has_no_link():
    """A slash in its name is enough. One such row made the feed fail for as long as it was news."""
    bare = {**row(minimum=None), "name": "Odd/1 b", "preferred_id": None}
    assert one_day(first=[bare]).findtext(f"{ATOM}content").split("\n")[3].startswith(
        "<li>Odd/1 b: mass 5 Earth masses (<a ")


def test_a_character_that_xml_does_not_have_costs_itself_and_not_the_feed():
    odd = {**row("New\x1f et al. 2026", minimum=None), "name": "Test\x00-1 b\uffff"}
    assert lines(first=[odd]) == ["Test-1 b: mass 5 Earth masses (New et al. 2026)"]


def test_an_entry_is_as_new_as_the_last_correction_in_it():
    """A reader shows an entry again when its date moves on, and not when its text does."""
    then, now = "2026-11-05", "2026-12-10"
    feed = read({**no_papers(), "first": [
        row(minimum=None), row(minimum=None, redated="2026-11-12"),
        row(minimum=None, released="2026-11-19")], "new": [row(numbers={}, also=[], redated=now)]})
    assert feed.findtext(f"{ATOM}updated") == f"{now}T00:00:00Z"
    assert {e.findtext(f"{ATOM}id")[-10:]: e.findtext(f"{ATOM}updated")[:10]
            for e in feed.iter(f"{ATOM}entry")} == {then: now, "2026-11-19": "2026-11-19"}


# ---- served --------------------------------------------------------------------------------------


@pytest.fixture
def reader(monkeypatch):
    """Asks the route for the feed of the example data. No database is needed."""
    route.papers_cache.reset()
    monkeypatch.setattr(route, "latest_papers", lambda _db: PAPERS)
    monkeypatch.setitem(app.dependency_overrides, route.optional_db, lambda: lambda: None)
    yield TestClient(app)
    route.papers_cache.reset()


def test_served_with_a_version_that_saves_the_next_reader_the_file(reader):
    got = reader.get("/papers.xml")
    assert got.status_code == 200
    assert got.headers["content-type"] == "application/atom+xml"  # the file says that it is UTF-8
    assert got.content == papers_feed.render(PAPERS, site_origin())
    assert got.content.startswith(b"<?xml version='1.0' encoding='utf-8'?>")
    version = got.headers["etag"]
    for sent in (version, f"W/{version}", version[:-1] + '-gzip"'):
        again = reader.get("/papers.xml", headers={"if-none-match": sent})
        assert (again.status_code, again.content, again.headers["etag"]) == (304, b"", version)
    assert reader.get("/papers.xml", headers={"if-none-match": '"another"'}).status_code == 200


def test_a_head_request_gets_the_headers(reader):
    got, head = reader.get("/papers.xml"), reader.head("/papers.xml")
    assert (head.status_code, head.content) == (200, b"")
    assert dict(head.headers) == dict(got.headers)


def test_when_the_database_is_away_a_reader_is_told_to_come_again(reader, monkeypatch):
    def away(_db):
        raise psycopg.OperationalError("away")

    monkeypatch.setattr(route, "latest_papers", away)
    got = reader.get("/papers.xml")
    assert (got.status_code, got.headers["retry-after"]) == (503, "10")


def test_every_page_says_where_the_feed_is():
    shell = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert (f'<link rel="alternate" type="application/atom+xml" title="ExoDossier · new papers" '
            f'href="{papers_feed.PATH}" />') in shell
