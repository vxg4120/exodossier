"""The pictures shared links preview with (api/share_card.py, api/routers/share.py).

``card_for`` and ``roman_card`` decide what a card says, so their wording is tested on planted
facts. ``draw`` and ``draw_roman`` only place it, so the drawing is tested for what goes wrong in
a layout: a text past the margin or on top of another. No database: what the endpoints read is
replaced.
"""

import io
import itertools
import pathlib
import re
import warnings
from urllib.parse import urlsplit

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from api import entity_head, queries, roman, share_card  # noqa: E402
from api.routers import share  # noqa: E402
from api.seo import load_routes, render_head, site_origin  # noqa: E402
from api.share_card import Fact, Figure, alt, card_for, draw, version  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
HOST = "exodossier.test"


def _facts(**over):
    facts = {
        "eid": 42, "preferred_id": "TOI-700 d", "name": "TOI-700 d", "disposition": "CONFIRMED",
        "period_days": 37.4239, "planet_radius_re": 1.073, "planet_mass_me": 1.57,
        "semi_major_axis_au": 0.163, "qualifiers": {}, "host": "TOI-700",
        "tic_id": "150428135", "teff_k": 3480.0, "distance_pc": 31.1, "disc_year": 2020,
        "disc_facility": "TESS", "discovery_method": "Transit",
        "claims": [
            {"attribute": "planet_radius_re", "source": source, "value": "1.1",
             "canonical_disposition": None, "qualifier": None}
            for source in ("ps", "exofop_toi")
        ],
        "identifiers": [], "conflict_attributes": ["planet_radius_re"],
    }
    return {**facts, **over}


def _roman(found=(), **coverage):
    return {
        "launched": roman.LAUNCHED,
        "exposures": {"total": 15096, "first_at": "2026-09-15T01:00:00+00:00",
                      "last_at": "2026-12-20T05:00:00+00:00"},
        "coverage": {"stars": 17512, "stars_imaged": 7756, "hosts_imaged": 1931, "planets": 6588,
                     "planets_imaged": 2727, "microlensing": 296, "microlensing_imaged": 58,
                     **coverage},
        "discoveries": [{"name": name} for name in found],
        "milestones": roman.milestones(),
        "milestones_as_of": roman.MILESTONES_AS_OF,
    }


def _field(*stars):
    return {"key": "kepler", "title": "Kepler field", "half": 540, "stars": list(stars),
            "imaged": sum(1 for s in stars if s[3])}


# ---- what a card says --------------------------------------------------------------------------


def test_a_card_carries_the_planets_own_numbers():
    card = card_for(_facts())
    assert (card.title, card.status, card.line) == (
        "TOI-700 d", "Confirmed planet", "orbits TOI-700 · discovered 2020")
    assert card.facts == (
        Fact("Radius", "1.07", "Earth radii"), Fact("Mass", "1.57", "Earth masses"),
        Fact("Year", "37.4", "days"), Fact("Distance", "101", "light-years"))
    assert (card.note, card.disagrees) == ("The sources disagree on radius", True)
    assert card.families == ("NASA", "ExoFOP")
    assert card.figure == Figure("size", 1.073, False)
    assert alt(card) == (
        "TOI-700 d: confirmed planet, orbits TOI-700, discovered 2020. Radius 1.07 Earth radii, "
        "mass 1.57 Earth masses, a year of 37.4 days, distance 101 light-years. The sources "
        "disagree on radius.")


def test_a_value_nobody_measured_is_not_shown_as_a_measurement():
    card = card_for(_facts(qualifiers={
        "planet_radius_re": "calculated", "planet_mass_me": "msini", "period_days": "lower_limit"}))
    assert [f.label for f in card.facts] == ["Est. radius", "Min. mass", "Year", "Distance"]
    assert card.facts[2].value == ">37.4"
    assert card.figure == Figure("size", 1.073, True)  # drawn with a dashed edge
    assert "Estimated radius 1.07 Earth radii, minimum mass 1.57 Earth masses" in alt(card)


@pytest.mark.parametrize("over, figure", [
    # a limit says how big the planet is not
    ({"qualifiers": {"planet_radius_re": "upper_limit"}}, Figure("orbit", 0.163, False)),
    ({"planet_radius_re": None}, Figure("orbit", 0.163, False)),
    ({"planet_radius_re": None, "semi_major_axis_au": None}, None),
    ({"disposition": "FALSE_POSITIVE"}, None),
], ids=["a limit", "no radius", "neither", "no planet there"])
def test_the_figure_shows_only_what_is_known(over, figure):
    assert card_for(_facts(**over)).figure == figure


def test_a_false_positive_is_not_called_a_planet():
    """K01611.01 is the eclipse of Kepler-16's two stars. Its card said that it orbits Kepler-16
    and that no disagreement is recorded "for this planet"."""
    card = card_for(_facts(disposition="FALSE_POSITIVE", host="Kepler-16", disc_year=None,
                           conflict_attributes=[]))
    assert (card.status, card.line) == ("False positive", "star Kepler-16")
    assert "planet" not in alt(card) and "orbits" not in alt(card)


def test_an_entry_that_nobody_has_judged_says_so():
    card = card_for(_facts(disposition=None, host="TIC 32421578", disc_year=None))
    assert (card.status, card.line) == ("No verdict yet", "star TIC 32421578")


def test_a_long_period_is_given_in_years():
    assert card_for(_facts(period_days=4331.0)).facts[2] == Fact("Year", "11.9", "years")
    assert card_for(_facts(period_days=999.4)).facts[2] == Fact("Year", "999", "days")


def test_a_note_names_as_much_as_fits_on_its_line(layout):
    everything = list(share_card._NOTE_WORD)
    assert card_for(_facts(conflict_attributes=everything[:4])).note == (
        "The sources disagree on status, radius, length of year and star temperature")
    assert card_for(_facts(conflict_attributes=everything)).note == (
        f"The sources disagree on status, radius, length of year and {len(everything) - 3} more")
    assert card_for(_facts(conflict_attributes=["disposition", "rstar_rsun", "depth_ppm",
                                                "duration_hr"])).note == (
        "The sources disagree on status, star radius, transit depth and 1 more")
    for n in range(1, 6):  # and never ends in the middle of a word
        for some in itertools.combinations(everything, n):
            boxes = layout(card_for(_facts(conflict_attributes=list(some))))
            assert not [b[4] for b in boxes if b[4].endswith("…")]
    calm = card_for(_facts(conflict_attributes=[]))
    assert (calm.note, calm.disagrees) == ("No disagreement between the sources is recorded", False)


def test_a_planet_of_one_source_is_not_said_to_be_without_disagreement(layout):
    for source, cited in entity_head._CITE.items():
        card = card_for(_facts(conflict_attributes=[], claims=[{"source": source}]))
        assert (card.note, card.disagrees) == (f"One source only: {cited}", False)
        assert not [b[4] for b in layout(card) if b[4].endswith("…")]  # it fits on its line


def test_the_version_changes_with_the_card_and_not_with_the_rebuild():
    before = version(card_for(_facts()))
    # a rebuild renumbers the planets, and a digit nobody sees can move
    assert version(card_for(_facts(eid=43, planet_radius_re=1.0730001))) != before
    assert version(card_for(_facts(eid=43))) == before
    assert version(card_for(_facts(planet_radius_re=1.2))) != before


# ---- where it puts it --------------------------------------------------------------------------


def test_the_roman_card_carries_the_pages_numbers():
    card = share_card.roman_card(_roman())
    assert [(f.label, f.value, f.unit) for f in card.facts] == [
        ("Stars imaged", "7,756", "of 17,512 here"), ("Their planets", "2,727", "confirmed"),
        ("Exposures", "15,096", "public at MAST")]
    assert share_card.roman_alt(card) == (
        "Roman Space Telescope: 7,756 of 17,512 catalogued stars imaged, with 2,727 confirmed "
        "planets around them, in 15,096 public exposures. Planets it discovers appear here once "
        "NASA's archive lists them.")
    assert version(card) == version(share_card.roman_card(_roman()))
    assert version(card) != version(share_card.roman_card(_roman(stars_imaged=7757)))


def test_the_roman_card_counts_the_planets_it_has_found():
    def note(*found):
        return share_card.roman_card(_roman(found)).note

    assert note("a") == "It has discovered 1 planet so far"
    assert note("a", "b") == "It has discovered 2 planets so far"


def test_the_roman_map_is_the_sky_as_the_page_draws_it():
    """North up and east to the left, imaged stars in the site's blue and the rest gray."""
    card = share_card.roman_card(_roman())
    png = share_card.draw_roman(card, _field(["NE", 400, 400, 3], ["SW", -400, -400, 0]), HOST)
    with Image.open(io.BytesIO(png)) as image:
        assert (image.format, image.size) == ("PNG", (1200, 630))
        # the map is 346 px square with its top right corner at (1136, 108)
        middle, reach = (1136 - 173, 108 + 173), 400 / 540 * 173
        ne = image.getpixel((round(middle[0] - reach), round(middle[1] - reach)))
        sw = image.getpixel((round(middle[0] + reach), round(middle[1] + reach)))
    assert ne[2] > 200 and ne[2] - ne[0] > 100
    assert 40 < min(sw) and max(sw) - min(sw) < 30


@pytest.fixture
def layout(monkeypatch):
    """layout(card) -> the boxes of every text the card draws, without drawing it."""
    boxes = []

    class Recorder(share_card._Pen):
        def text(self, x, y, text, font, size, fill, anchor="ls", spacing=0):
            width = self.width(text, font, size, spacing)
            left = x - {"l": 0, "m": width / 2, "r": width}[anchor[0]]
            boxes.append((left, y - size * 0.72, left + width, y + size * 0.02, text))

        def png(self, stamp=""):
            return b""

    monkeypatch.setattr(share_card, "_Pen", Recorder)

    def run(card):
        boxes.clear()
        draw(card, HOST)
        return list(boxes)

    run.boxes = boxes
    return run


def _collisions(boxes):
    out = [f"{t!r} runs from {x0:.0f} to {x1:.0f}" for x0, _, x1, _, t in boxes
           if x0 < share_card._LEFT - 1 or x1 > share_card._RIGHT + 1]
    for i, (ax0, ay0, ax1, ay1, a) in enumerate(boxes):
        for bx0, by0, bx1, by1, b in boxes[i + 1:]:
            if ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1:
                out.append(f"{a!r} is on top of {b!r}")
    return out


_AWKWARD = {
    "plain": {},
    "the longest name on record": {
        "name": "WISEP J121756.91+162640.2 A b", "host": "WISEP J121756.91+162640.2 A"},
    "a long name and nothing else": {
        "name": "2MASS J01033563-5515561 AB b", "host": None, "disc_year": None,
        "planet_radius_re": None, "planet_mass_me": None, "period_days": None,
        "distance_pc": None, "semi_major_axis_au": None, "claims": []},
    "every number wide": {
        "planet_radius_re": 24.88, "planet_mass_me": 25426.0, "period_days": 402000000.0,
        "distance_pc": 8500.0,
        "qualifiers": {"planet_mass_me": "msini", "period_days": "lower_limit"}},
    "far smaller than Earth": {"planet_radius_re": 0.02},
    "far larger than Earth": {"planet_radius_re": 77.3},
    "a wide orbit": {"planet_radius_re": None, "semi_major_axis_au": 6500.0},
    "a tight orbit": {"planet_radius_re": None, "semi_major_axis_au": 0.0044},
    "every disagreement": {"conflict_attributes": list(share_card._NOTE_WORD)},
    "a disposition the card has no word for": {"disposition": "SOMETHING_NEW"},
    "no disposition": {"disposition": None},
}


@pytest.mark.parametrize("over", _AWKWARD.values(), ids=_AWKWARD.keys())
def test_no_text_leaves_the_card_or_covers_another(layout, over):
    assert _collisions(layout(card_for(_facts(**over)))) == []


@pytest.mark.parametrize("over", _AWKWARD.values(), ids=_AWKWARD.keys())
def test_every_card_is_a_picture_of_the_size_the_head_declares(over):
    png = draw(card_for(_facts(**over)), HOST)
    with Image.open(io.BytesIO(png)) as image:
        assert (image.format, image.size) == ("PNG", (1200, 630))
    assert len(png) < 300_000


@pytest.mark.parametrize("found, coverage, exposures", [
    ((), {}, 15096),
    (range(1_250), {"stars": 217512, "stars_imaged": 187756, "planets_imaged": 126588}, 2_750_960),
])
def test_the_roman_card_fits_today_and_after_years_of_surveys(layout, found, coverage, exposures):
    data = _roman(found, **coverage)
    data["exposures"]["total"] = exposures
    field = {**_field(["a", 0, 0, 1]), "stars": [["a", 0, 0, 1]] * 126588, "imaged": 126588}
    layout.boxes.clear()
    share_card.draw_roman(share_card.roman_card(data), field, HOST)
    assert _collisions(layout.boxes) == []


def test_the_sites_own_card_fits(layout):
    share_card.draw_site(HOST)
    assert _collisions(layout.boxes) == []


def test_the_sites_own_card_is_in_place():
    shell = (WEB / "index.html").read_text(encoding="utf-8")
    image = load_routes()["site"]["image"]
    for tag in ("og:image", "twitter:image"):
        assert f'"{tag}" content="{site_origin()}{image["path"]}"' in shell
        assert f'"{tag}:alt" content="{image["alt"]}"' in shell
    # drawn by the design in api/share_card.py, for the address the site is at: if this fails, run
    # scripts/make_og.py
    with Image.open(WEB / "public" / "og.png") as picture:
        assert picture.size == (1200, 630)
        assert picture.info["card"] == share_card.site_stamp(urlsplit(site_origin()).netloc)


# ---- how it is served --------------------------------------------------------------------------


@pytest.fixture
def serving(monkeypatch):
    """serving(facts) -> a client of the app in which every identifier has these facts. Nothing
    else in the endpoint reads the database, so none is needed."""
    from fastapi.testclient import TestClient

    from api.main import app

    asked = []

    def serve(facts):
        def facts_for(ident):
            asked.append(ident)
            return facts

        monkeypatch.setattr(entity_head, "facts_for", facts_for)
        return TestClient(app, follow_redirects=False)

    serve.asked = asked
    share.recent._items.clear()
    return serve


def test_the_card_is_served_as_a_picture_anyone_may_keep(serving):
    api = serving(_facts(name="Teegarden's Star b"))
    r = api.get("/og/target/Teegarden's%20Star%20b.png?v=0123456789")
    assert serving.asked == ["Teegarden's Star b"]
    assert (r.status_code, r.headers["content-type"]) == (200, "image/png")
    assert r.headers["cache-control"] == "public, max-age=86400"
    assert r.content.startswith(b"\x89PNG")

    again = api.get("/og/target/Teegarden's%20Star%20b.png",
                    headers={"if-none-match": r.headers["etag"]})
    assert (again.status_code, again.content) == (304, b"")
    head = api.head("/og/target/Teegarden's%20Star%20b.png")
    assert (head.status_code, head.headers["etag"]) == (200, r.headers["etag"])


def test_a_card_is_drawn_once_however_often_it_is_fetched(serving, monkeypatch):
    drawn = []
    monkeypatch.setattr(share_card, "draw", lambda card, host: drawn.append(host) or b"\x89PNG")
    api = serving(_facts())
    for ident in ("TOI-700%20d", "700.01", "TOI-700%20d"):
        assert api.get(f"/og/target/{ident}.png").status_code == 200
    assert len(drawn) == 1
    assert drawn[0] == site_origin().removeprefix("https://")


def test_no_planet_is_a_404_and_no_database_the_sites_own_card(serving):
    r = serving(entity_head.MISSING).get("/og/target/nobody.png")
    assert (r.status_code, r.headers["cache-control"]) == (404, "public, max-age=300")
    r = serving(None).get("/og/target/TOI-700%20d.png")
    assert (r.status_code, r.headers["location"], r.headers["cache-control"]) == (
        302, "/og.png", "no-store")


def test_the_page_head_points_at_the_card_the_endpoint_serves(serving):
    facts = _facts(name='TOI-700 "d"', preferred_id="TOI-700 d")
    origin = site_origin()
    head = entity_head.compose(facts, origin)
    shell = (WEB / "index.html").read_text(encoding="utf-8")
    out, status = render_head(shell, "/target/700.01", head=head)
    assert status == 200

    def content(key):
        return re.search(rf'<meta (?:property|name)="{key}" content="([^"]*)"', out).group(1)

    url = f"{origin}/og/target/TOI-700%20d.png?v={version(card_for(facts))}"
    assert content("og:image") == content("twitter:image") == url
    assert content("og:image:alt") == content("twitter:image:alt")
    assert content("og:image:alt").startswith("TOI-700 &quot;d&quot;: confirmed planet")
    r = serving(facts).get(url.removeprefix(origin))
    assert r.headers["etag"] == f'"{url.rsplit("=", 1)[1]}"'

    # a page without a card of its own keeps the site's
    plain, _ = render_head(shell, "/conflicts")
    assert f'"og:image" content="{origin}{load_routes()["site"]["image"]["path"]}"' in plain


def test_the_roman_page_points_at_a_card_of_its_own(serving, monkeypatch):
    data = _roman()
    monkeypatch.setattr(roman, "cached_summary", lambda: data)
    monkeypatch.setattr(roman, "cached_sky", lambda: {"fields": [_field(["a", 0, 0, 1])]})
    image = roman.page_head(data, site_origin(), "t", "d", "h")["image"]
    assert re.fullmatch(r"/og/roman\.png\?v=[0-9a-f]{10}", image["path"])
    assert image["alt"].startswith("Roman Space Telescope: 7,756 of 17,512")
    api = serving(None)
    r = api.get(image["path"])
    assert (r.status_code, r.headers["content-type"]) == (200, "image/png")
    assert r.headers["etag"] == f'"{image["path"].rsplit("=", 1)[1]}"'
    assert api.get("/og/roman.png", headers={"if-none-match": r.headers["etag"]}
                   ).status_code == 304


def test_without_exposures_or_a_database_the_roman_page_keeps_the_sites_card(serving, monkeypatch):
    def refused():
        raise OSError("connection refused")

    empty = _roman()
    empty["exposures"] = {"total": 0, "first_at": None, "last_at": None}
    monkeypatch.setattr(roman, "cached_sky", lambda: {"fields": [_field()]})
    api = serving(None)
    for summary in (lambda: empty, refused):
        monkeypatch.setattr(roman, "cached_summary", summary)
        r = api.get("/og/roman.png")
        assert (r.status_code, r.headers["location"], r.headers["cache-control"]) == (
            302, "/og.png", "no-store")
    head = roman.page_head(empty, site_origin(), "t", "d", "h")
    shell = (WEB / "index.html").read_text(encoding="utf-8")
    out, _ = render_head(shell, "/roman", head=head)
    own = load_routes()["site"]["image"]["path"]
    assert f'"og:image" content="{site_origin()}{own}"' in out


def test_the_card_has_a_word_for_every_disposition():
    assert set(queries.DISPOSITIONS) <= set(share_card._STATUS)
