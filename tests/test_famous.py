"""The prerendered planet dossier (api/entity_head.dossier_body), the famous planets' payload
(api/famous.py, GET /api/planets/famous) and the /planets page built from it.

The pure tests compose from planted facts. The served tests replace the database reads. The
db-marked tests plant a graph (clean_graph: truncated and rolled back) and read the payload back
through ``api.queries``.
"""

import contextlib
import html
import json
import os
import pathlib
import re
import warnings

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from api import entity_head, famous, graph_stamp, queries  # noqa: E402
from api.entity_head import archive_table, compose, dossier_body, summary_for  # noqa: E402
from api.routers import sitemap  # noqa: E402
from api.seo import load_routes, render_body, render_head  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")

ORIGIN = load_routes()["site"]["origin"]

SHELL = f"""<!doctype html>
<html><head>
<title>ExoDossier · Exoplanet Conflict Explorer</title>
<meta name="description" content="root description" />
<link rel="canonical" href="{ORIGIN}/" />
<meta property="og:title" content="root" />
<meta property="og:description" content="root description" />
<meta property="og:url" content="{ORIGIN}/" />
<meta name="twitter:title" content="root" />
<meta name="twitter:description" content="root description" />
</head><body><div id="root"></div></body></html>"""


def _claim(attribute, source, value, canon=None, qualifier=None):
    return {"attribute": attribute, "source": source, "value": value,
            "canonical_disposition": canon, "qualifier": qualifier}


def _facts(**over):
    """Kepler-452 b as the graph might hold it: the composite table and three publications in the
    per-publication table, and a KOI row that still lists a candidate."""
    facts = {
        "eid": 7,
        "preferred_id": "Kepler-452 b",
        "name": "Kepler-452 b",
        "disposition": "CONFIRMED",
        "period_days": 384.843,
        "planet_radius_re": 1.63,
        "host": "Kepler-452",
        "tic_id": None,
        "teff_k": 5757.0,
        "disc_facility": "Kepler",
        "claims": [
            _claim("disposition", "pscomppars", "Confirmed", "CONFIRMED"),
            _claim("disposition", "koi", "CANDIDATE", "CANDIDATE"),
            _claim("planet_radius_re", "pscomppars", "1.63"),
            _claim("planet_radius_re", "ps", "1.5"),
            _claim("planet_radius_re", "ps", "1.63"),
            _claim("planet_radius_re", "koi", "1.09"),
            _claim("period_days", "pscomppars", "384.843"),
            _claim("period_days", "koi", "384.847"),
            _claim("depth_ppm", "koi", "195.6"),
            _claim("teff_k", "pscomppars", "5757"),
        ],
        "ps_references": {"planet_radius_re": 3},
        "identifiers": [
            {"id_type": "koi", "id_value": "K07016.01", "owner": "candidate"},
            {"id_type": "name", "id_value": "Kepler-452 b", "owner": "candidate"},
            {"id_type": "kic", "id_value": "8311864", "owner": "star"},
            {"id_type": "gaia_dr3", "id_value": "2130629395488380672", "owner": "star"},
            {"id_type": "name", "id_value": "Kepler-452", "owner": "star"},
        ],
        "qualifiers": {},
        "conflict_attributes": ["disposition", "planet_radius_re"],
    }
    return {**facts, **over}


def _body(out: str) -> str:
    return out[out.index('<div id="root">'):]


def _jsonld(doc: str) -> dict:
    m = re.search(r'<script type="application/ld\+json" data-route-meta="">(.*?)</script>',
                  doc, re.S)
    return json.loads(m.group(1))


def _attr(doc: str, tag_match: str, attr: str) -> str | None:
    m = re.search(rf"<[^>]*?{tag_match}[^>]*?>", doc, re.S)
    if m is None:
        return None
    v = re.search(rf'\b{attr}="([^"]*)"', m.group(0))
    return html.unescape(v.group(1)) if v else None


# ---- the planet dossier body -----------------------------------------------------------------


def test_the_archive_table_has_a_row_per_attribute_and_a_column_per_source():
    t = archive_table(_facts())
    assert t["caption"] == "What each archive says"
    assert t["columns"] == ["NASA Archive, composite table", "NASA Archive, per publication",
                            "Kepler KOI table"]
    rows = {r["label"]: r["cells"] for r in t["rows"]}
    assert list(rows) == ["Disposition", "Planet radius (Earth radii)", "Orbital period (days)",
                          "Transit depth (ppm)", "Host Teff (K)"]
    assert rows["Disposition"] == ["Confirmed", "", "CANDIDATE"]
    # the per-publication table: its range and how many references, not every row
    assert rows["Planet radius (Earth radii)"] == ["1.63", "1.5 to 1.63 (3 references)", "1.09"]
    assert rows["Orbital period (days)"] == ["384.843", "", "384.847"]
    assert rows["Transit depth (ppm)"] == ["", "", "195.6"]


def test_an_estimated_radius_names_the_mass_it_comes_from():
    guess = [{**_claim("planet_radius_re", "pscomppars", "14.2"), "qualifier": "calculated"}]
    for mass, words in ((None, "mass"), ("msini", "minimum mass")):
        kinds = {"planet_radius_re": "calculated", **({"planet_mass_me": mass} if mass else {})}
        t = archive_table(_facts(claims=guess, qualifiers=kinds, ps_references={}))
        assert t["rows"][0]["cells"] == [f"14.2, estimated from the {words}"]


def test_a_planet_seen_beside_its_star_has_a_separation_and_not_an_orbit_size():
    claims = [_claim("semi_major_axis_au", "pscomppars", "2.6")]
    for method, label in (("Microlensing", "Separation from its star (au)"),
                          ("Imaging", "Separation from its star (au)"),
                          ("Transit", "Orbit size (au)"), (None, "Orbit size (au)")):
        t = archive_table(_facts(claims=claims, discovery_method=method, ps_references={}))
        assert t["rows"] == [{"label": label, "cells": ["2.6"]}]


def test_a_disposition_cell_keeps_the_sources_word_and_adds_the_canonical_one_when_it_differs():
    t = archive_table(_facts(claims=[_claim("disposition", "exofop_toi", "PC", "CANDIDATE"),
                                     _claim("disposition", "exofop_toi", "FP", "FALSE_POSITIVE")]))
    assert t["rows"][0]["cells"] == ["FP (false positive) / PC (candidate)"]


def test_one_reference_shows_its_value_alone_and_values_without_citations_are_counted():
    t = archive_table(_facts(claims=[_claim("planet_radius_re", "ps", "1.5")],
                             ps_references={"planet_radius_re": 1}))
    assert t["rows"][0]["cells"] == ["1.5"]
    t = archive_table(_facts(claims=[_claim("planet_radius_re", "exofop_toi", "1.5"),
                                     _claim("planet_radius_re", "exofop_toi", "1.7")],
                             ps_references={}))
    assert t["rows"][0]["cells"] == ["1.5 to 1.7 (2 values)"]


def test_a_cell_names_each_kind_of_value_it_holds():
    """51 Peg b's radius: one paper gives it, the composite worked it out from the mass."""
    def cell(attribute, *claims):
        facts = _facts(claims=[_claim(attribute, *c[:2], qualifier=c[2]) for c in claims],
                       ps_references={}, conflict_attributes=[])
        return archive_table(facts)["rows"][0]["cells"][0]

    assert cell("planet_radius_re", ("pscomppars", "13.2", "calculated")) == (
        "13.2, estimated from the mass")
    assert cell("planet_mass_me", ("pscomppars", "3.6", "calculated")) == (
        "3.6, estimated from the radius")
    assert cell("planet_mass_me", ("ps", "146", "msini"), ("ps", "150", "msini"),
                ("ps", "152", None)) == "152; minimum mass 146 to 150 (3 values)"
    assert cell("planet_radius_re", ("ps", "20", "upper_limit")) == "upper limit 20"
    assert cell("planet_radius_re", ("ps", "20", "upper_limit"), ("ps", "30", "upper_limit"),
                ("ps", "1", "lower_limit")) == (
        "lower limit 1; upper limits 20 to 30 (3 values)")


def test_what_does_not_count_is_no_end_of_a_cells_range():
    """Kepler-1999 b was served as "3.29 to 4282.98" and as four verdicts of one table, while the
    page above it said that nobody disagrees on either."""
    def cells(*claims, **over):
        return archive_table(_facts(claims=[
            {**_claim(*c[:4]), "set_aside": c[4]} for c in claims], **over))["rows"][0]["cells"]

    assert cells(("planet_radius_re", "ps", "3.29", None, None),
                 ("planet_radius_re", "ps", "4282.98", None, "superseded_table"),
                 ps_references={"planet_radius_re": 2}) == [
        "3.29 (2 references, 1 value set aside)"]
    assert cells(("teff_k", "ps", "2520", None, None), ("teff_k", "ps", "2566", None, None),
                 ("teff_k", "ps", "5780", None, "tess_default"),
                 ps_references={"teff_k": 5}) == [
        "2520 to 2566 (5 references, 1 value set aside)"]
    # nothing else to show: the value, and why it does not count
    assert cells(("teff_k", "nea_toi", "5780", None, "tess_default")) == [
        "5780 (TESS default, not measured)"]
    assert cells(("planet_radius_re", "koi", "412", None, "larger_than_sun")) == [
        "412 (larger than the Sun)"]
    # a reason newer than this text
    assert cells(("teff_k", "koi", "1", None, "of_the_future")) == ["1 (set aside)"]
    assert cells(("disposition", "ps", "Published Confirmed", "CONFIRMED", None),
                 ("disposition", "ps", "Kepler Project Candidate (q1_q17_dr24_koi)", "CANDIDATE",
                  "solution_label"),
                 ("disposition", "ps", "Published Candidate", "CANDIDATE", "solution_label")) == [
        "Published Confirmed (confirmed), 2 labels set aside"]


def test_a_planet_with_one_source_is_not_said_to_have_no_disagreement():
    """One table has nobody to disagree with, so "no disagreement" says nothing about it."""
    def line(*sources, conflicts=()):
        return entity_head.conflict_line(_facts(
            claims=[_claim("planet_radius_re", s, "1.5") for s in sources],
            conflict_attributes=list(conflicts)))

    assert line("koi") == "One source only: the Kepler KOI table."
    assert line("exofop_ctoi") == "One source only: ExoFOP's CTOI table."
    assert line("ps", "pscomppars") == (
        "No disagreement between these sources is recorded.")
    assert line("koi", "ps", conflicts=["planet_radius_re"]) == "The sources disagree on radius."
    said = [b.get("text") for b in dossier_body(_facts(
        claims=[_claim("planet_radius_re", "koi", "1.74")], conflict_attributes=[]))["blocks"]]
    assert "One source only: the Kepler KOI table." in said
    assert not any("No disagreement" in text for text in said if text)


def test_the_summary_says_what_kind_of_value_it_gives_and_cites_that_value():
    facts = _facts(
        planet_radius_re=2.35, planet_mass_me=5.5, period_days=None,
        qualifiers={"planet_radius_re": "calculated"}, conflict_attributes=[],
        claims=[_claim("planet_radius_re", "ps", "2.35", qualifier="upper_limit"),
                _claim("planet_radius_re", "pscomppars", "2.35", qualifier="calculated"),
                _claim("planet_mass_me", "ps", "5.5")])
    text = summary_for(facts)
    assert "has an estimated radius of 2.35 Earth radii" in text
    assert "a mass of 5.5 Earth masses" in text
    # a mass worked out from the radius adds nothing to a sentence that gives the radius
    facts = _facts(planet_mass_me=3.6, qualifiers={"planet_mass_me": "calculated"})
    assert "mass" not in summary_for(facts)


def test_the_summary_cites_the_source_of_each_value_it_states():
    s = summary_for(_facts())
    assert s == ("Kepler-452 b is listed as confirmed, orbits Kepler-452, has a radius of 1.63 "
                 "Earth radii and has an orbital period of 385 days, according to the NASA "
                 "Archive's composite table.")
    # a value no source row carries is stated without a citation, never with an invented one
    s = summary_for(_facts(planet_radius_re=2.0, claims=[_claim("period_days", "koi", "384.843")]))
    assert s == ("Kepler-452 b is listed as confirmed, orbits Kepler-452, has a radius of 2 Earth "
                 "radii and has an orbital period of 385 days (the Kepler KOI table).")


def test_a_false_positive_orbits_nothing():
    """K01611.01 is the eclipse of Kepler-16's two stars, and its page said that it orbits them."""
    s = summary_for(_facts(
        name="KOI K01611.01", disposition="FALSE_POSITIVE", host="Kepler-16",
        planet_radius_re=23.2, period_days=41.077590334,
        claims=[_claim("disposition", "koi", "FALSE POSITIVE", "FALSE_POSITIVE"),
                _claim("planet_radius_re", "koi", "23.2"),
                _claim("period_days", "koi", "41.077590334")]))
    assert s == ("KOI K01611.01 is listed as false positive, was seen at Kepler-16, has a radius "
                 "of 23.2 Earth radii and has an orbital period of 41.1 days, according to the "
                 "Kepler KOI table.")


def test_missing_fields_are_left_out_rather_than_filled_in():
    bare = _facts(disposition=None, planet_radius_re=None, period_days=None, host=None,
                  disc_facility=None, claims=[], identifiers=[], conflict_attributes=[],
                  ps_references={})
    body = dossier_body(bare)
    kinds = [b["type"] for b in body["blocks"]]
    assert body["heading"] == "Kepler-452 b"
    assert "table" not in kinds
    assert summary_for(bare) is None
    assert body["blocks"][0] == {
        "type": "p", "text": "No disagreement between these sources is recorded."}
    assert body["blocks"][-1] == {"type": "list", "items": [entity_head.PLANETS_LINK]}


def test_the_dossier_body_is_rendered_into_the_prerender_with_the_site_nav():
    head = compose(_facts(), ORIGIN)
    out, status = render_head(SHELL, "/target/K07016.01", head=head)
    assert status == 200
    body = _body(out)
    assert body.startswith('<div id="root"><div class="prerender"><h1>Kepler-452 b</h1><p>')
    assert "<caption>What each archive says</caption>" in body
    assert "<td>1.5 to 1.63 (3 references)</td>" in body
    assert "<p>The sources disagree on disposition and radius.</p>" in body
    assert "<li>KOI: K07016.01</li>" in body and "<li>Gaia DR3: 2130629395488380672</li>" in body
    assert "<li>KIC: 8311864</li>" in body
    assert '<a href="/planets">' in body
    assert '<nav aria-label="ExoDossier">' in body and '<a href="/conflicts">' in body
    assert body.count("<h1>") == 1


def test_entity_text_in_the_dossier_body_is_escaped():
    evil = '<img src=x onerror="alert(1)"> & </td>'
    head = compose(_facts(name=evil, host=evil, preferred_id="42",
                          claims=[_claim("planet_radius_re", "koi", evil)],
                          identifiers=[{"id_type": "toi", "id_value": evil,
                                        "owner": "candidate"}]), ORIGIN)
    out, _ = render_head(SHELL, "/target/42", head=head)
    body = _body(out)
    assert "<img" not in body and "</td> &" not in body
    assert html.escape(evil) in body


def test_render_body_links_only_to_site_paths():
    out = render_body({"heading": "x", "blocks": [{"type": "list", "items": [
        {"href": "javascript:alert(1)", "text": "a"}, {"href": "//evil.example", "text": "b"},
        {"href": "/target/TOI-700%20d", "text": "c", "details": ["d & e."]}]}]})
    assert out == ('<h1>x</h1><ul><li>a</li><li>b</li>'
                   '<li><a href="/target/TOI-700%20d">c</a> d &amp; e.</li></ul>')


def test_render_body_refuses_hrefs_a_browser_reads_as_another_host():
    # browsers read a backslash as a slash, so "/\\host" is "//host"
    for href in ("/\\evil.example", "/\\/evil.example", "/target/a\\b", "/x\ty", "/x\ny",
                 "/ evil", "\\evil.example"):
        out = render_body({"heading": "x", "blocks": [{"type": "list", "items": [
            {"href": href, "text": "a"}]}]})
        assert out == "<h1>x</h1><ul><li>a</li></ul>", href
    out = render_body({"heading": "x", "blocks": [{"type": "list", "items": [
        {"href": "/planets", "text": "a"}, {"href": "/target/%2F%5Cx", "text": "b"}]}]})
    assert '<a href="/planets">a</a>' in out and '<a href="/target/%2F%5Cx">b</a>' in out


def test_the_archive_table_counts_distinct_numbers_not_distinct_texts():
    facts = _facts(claims=[_claim("planet_radius_re", "exofop_toi", "1.5"),
                           _claim("planet_radius_re", "exofop_toi", "1.50")],
                   ps_references={})
    table = archive_table(facts)
    assert table["rows"][0]["cells"] == ["1.5"]
    facts["claims"].append(_claim("planet_radius_re", "exofop_toi", "1.6"))
    assert archive_table(facts)["rows"][0]["cells"] == ["1.5 to 1.6 (2 values)"]


# ---- the famous payload ------------------------------------------------------------------------


def test_every_famous_entry_has_a_nasa_name_and_its_search_spellings():
    names = [n for n, _a in famous.FAMOUS]
    assert len(names) == len(set(names)) == 24
    assert "Proxima Cen b" in names and "TRAPPIST-1 h" in names
    aliases = dict(famous.FAMOUS)
    assert {"Proxima b", "Proxima Centauri b"} <= set(aliases["Proxima Cen b"])
    assert "Kepler 22b" in aliases["Kepler-22 b"] and "K2-18b" in aliases["K2-18 b"]


def test_a_famous_entry_is_the_contract_built_from_the_head_facts():
    e = famous.entry(_facts(), "Kepler-452 b", ("Kepler-452b",))
    assert e == {
        "name": "Kepler-452 b",
        "aliases": ["Kepler-452b"],
        "path": "/target/Kepler-452%20b",
        "host": "Kepler-452",
        "disposition": "CONFIRMED",
        "radius_re": 1.63,
        "radius_qualifier": None,
        "mass_is_minimum": False,
        "period_days": 384.843,
        "disc_facility": "Kepler",
        "sources": ["NASA", "KOI"],
        "conflicts": ["disposition", "planet_radius_re"],
        "radius_range": [1.09, 1.63],
    }
    one = famous.entry(_facts(claims=[_claim("planet_radius_re", "ps", "1.6"),
                                      _claim("planet_radius_re", "pscomppars", "1.6")],
                              preferred_id=None), "Kepler-452 b", ())
    assert one["radius_range"] is None
    assert one["path"] == "/target/Kepler-452%20b"  # no stable id: the address it was found by


@pytest.mark.parametrize(
    ("qualifier", "text"),
    [(None, "Radius 14.1 Earth radii."),
     ("calculated", "Radius about 14.1 Earth radii, estimated from the mass."),
     ("upper_limit", "Radius less than 14.1 Earth radii."),
     ("lower_limit", "Radius more than 14.1 Earth radii.")],
)
def test_the_list_says_when_a_famous_planets_radius_is_not_a_measurement(qualifier, text):
    facts = _facts(planet_radius_re=14.1, conflict_attributes=[],
                   qualifiers={"planet_radius_re": qualifier} if qualifier else {},
                   claims=[_claim("planet_radius_re", "pscomppars", "14.1", qualifier=qualifier)])
    e = famous.entry(facts, "51 Pegasi b", ())
    assert e["radius_qualifier"] == qualifier
    assert text in famous._details(e)
    # by the motion of its star alone a planet's mass is known as a minimum
    facts["qualifiers"]["planet_mass_me"] = "msini"
    assert text.replace("the mass", "the minimum mass") in famous._details(
        famous.entry(facts, "51 Pegasi b", ()))


def test_an_estimate_beside_one_measurement_is_no_range_of_claims():
    facts = _facts(claims=[_claim("planet_radius_re", "ps", "21.3"),
                           _claim("planet_radius_re", "pscomppars", "13.2",
                                  qualifier="calculated")])
    assert famous.entry(facts, "51 Pegasi b", ())["radius_range"] is None


def test_a_value_nasa_has_replaced_is_no_end_of_the_range():
    replaced = {**_claim("planet_radius_re", "ps", "17.6"), "set_aside": "superseded_table"}
    facts = _facts(claims=[_claim("planet_radius_re", "ps", "1.6"),
                           _claim("planet_radius_re", "pscomppars", "1.63"), replaced])
    assert famous.entry(facts, "Kepler-452 b", ())["radius_range"] == [1.6, 1.63]


def test_a_radius_range_never_prints_the_same_number_at_both_ends():
    def details(lo, hi):
        p = famous.entry(_facts(claims=[_claim("planet_radius_re", "pscomppars", lo),
                                        _claim("planet_radius_re", "ps", hi)],
                                conflict_attributes=["planet_radius_re"]), "x", ())
        return famous._details(p)

    assert "Radius claims range from 1.116 to 1.121 Earth radii." in details("1.116", "1.121")
    assert "Radius claims range from 1.07 to 1.073 Earth radii." in details("1.073", "1.07")
    # ends that round apart keep the page's rounding
    assert "Radius claims range from 1.09 to 1.63 Earth radii." in details("1.09", "1.63")
    assert famous.range_text(1.0, 1.0004) == ("1", "1.0004")


def test_a_disagreement_inside_one_archive_is_not_called_a_disagreement_between_archives():
    # two NASA tables disagree; no second archive has a claim
    p = famous.entry(_facts(claims=[_claim("planet_radius_re", "ps", "1.07"),
                                    _claim("planet_radius_re", "ps", "1.073"),
                                    _claim("planet_radius_re", "pscomppars", "1.30")],
                            conflict_attributes=["planet_radius_re"]), "Proxima Cen b", ())
    assert p["sources"] == ["NASA"]
    text = " ".join(famous._details(p))
    assert "Archives with claims: NASA." in text
    assert "The sources disagree on radius." in text
    assert "archives disagree" not in text.lower()
    assert "archives disagree" not in famous.INTRO.lower()


def _payload():
    return {"planets": [
        famous.entry(_facts(), "Kepler-452 b", ("Kepler-452b", "Kepler 452b")),
        famous.entry(_facts(name="TOI-700 d", preferred_id="TOI-700 d", host="TOI-700",
                            claims=[], conflict_attributes=[]), "TOI-700 d", ("TOI-700d",)),
    ], "missing": ["LTT 9779 b"], "named": [
        {"name": "Dimidium", "planet": "51 Peg b", "host": "51 Peg", "host_name": "Helvetios",
         "path": "/target/51%20Peg%20b"},
        {"name": "Smertrios", "planet": "HD 149026 b", "host": "HD 149026", "host_name": None,
         "path": "/target/HD%20149026%20b"},
    ]}


def test_the_planets_page_lists_each_planet_with_a_link_and_matching_json_ld():
    entry = sitemap.load_routes()  # the route table the page takes its title from
    route = next(r for r in entry["routes"] if r["pattern"] == "/planets")
    head = famous.planets_head(_payload(), ORIGIN, route["title"], route["description"],
                               "Famous exoplanets: what each archive says")
    out, status = render_head(SHELL, "/planets", head=head)
    assert status == 200
    assert _attr(out, 'rel="canonical"', "href") == f"{ORIGIN}/planets"
    assert re.search(r"<title>(.*?)</title>", out).group(1) == html.escape(route["title"])
    body = _body(out)
    assert "<h1>Famous exoplanets: what each archive says</h1>" in body
    assert f"<p>{html.escape(famous.INTRO)}</p>" in body
    links = re.findall(r'<li><a href="(/target/[^"]+)">([^<]+)</a>', body)
    assert links == [("/target/Kepler-452%20b", "Kepler-452 b"),
                     ("/target/TOI-700%20d", "TOI-700 d"),
                     ("/target/51%20Peg%20b", "Dimidium"),
                     ("/target/HD%20149026%20b", "Smertrios")]
    assert f"<h2>{famous.NAMED_TITLE}</h2>" in body
    assert "51 Peg b, around Helvetios." in body and "HD 149026 b." in body
    assert "Also written Kepler-452b and Kepler 452b." in body
    assert "Host star Kepler-452." in body
    assert "Radius claims range from 1.09 to 1.63 Earth radii." in body
    assert "Orbital period 385 days." in body
    assert "The sources disagree on disposition and radius." in body
    assert "No disagreement between the sources is recorded." in body
    assert "archives disagree" not in body
    assert "LTT 9779 b" not in body  # a name that did not resolve is not listed
    ld = _jsonld(out)
    assert ld["@type"] == "CollectionPage" and ld["url"] == f"{ORIGIN}/planets"
    items = ld["mainEntity"]["itemListElement"]
    assert [(i["position"], i["name"], i["url"]) for i in items] == [
        (1, "Kepler-452 b", f"{ORIGIN}/target/Kepler-452%20b"),
        (2, "TOI-700 d", f"{ORIGIN}/target/TOI-700%20d"),
    ]


def test_the_planets_route_has_static_copy_without_numbers_or_dashes():
    route = next(r for r in load_routes()["routes"] if r["pattern"] == "/planets")
    for text in (route["title"], route["description"], famous.INTRO):
        assert not re.search(r"\d", text)
        assert "–" not in text and "—" not in text


def test_without_the_payload_the_planets_page_gets_the_generic_head(monkeypatch):
    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(famous, "payload", down)
    assert famous.lookup_head(ORIGIN) is None
    out, status = render_head(SHELL, "/planets", head=None)
    assert status == 200
    assert "<h1>Famous exoplanets: what each archive says</h1>" in _body(out)
    assert 'application/ld+json' not in out


@pytest.fixture
def _cold_famous():
    famous._forget()
    graph_stamp.graph.reset()
    yield
    famous._forget()
    graph_stamp.graph.reset()


@pytest.mark.usefixtures("_cold_famous")
def test_the_payload_is_computed_once_and_dropped_on_a_graph_rebuild(monkeypatch):
    import api.deps

    @contextlib.contextmanager
    def bounded(**kwargs):
        yield object()

    calls = []
    monkeypatch.setattr(api.deps, "bounded_db", bounded)
    monkeypatch.setattr(graph_stamp.graph, "check", lambda: None)
    monkeypatch.setattr(famous, "compute", lambda conn: calls.append(1) or _payload())
    assert famous.payload() == _payload()
    assert famous.payload() == _payload()
    assert len(calls) == 1
    graph_stamp.graph.observe("build-1")
    graph_stamp.graph.observe("build-2")
    famous.payload()
    assert len(calls) == 2


@pytest.mark.usefixtures("_cold_famous")
def test_a_payload_read_before_a_rebuild_is_not_kept_after_it(monkeypatch):
    """It takes seconds to compute and is kept for hours, and the rebuild waits for no reader."""
    import api.deps

    @contextlib.contextmanager
    def bounded(**kwargs):
        yield object()

    graph = ["old", "new"]

    def compute(conn):
        read = graph.pop(0)
        if read == "old":  # another request notices the rebuild that commits meanwhile
            graph_stamp.graph.observe("build-2")
        return {"planets": [], "missing": [read]}

    monkeypatch.setattr(api.deps, "bounded_db", bounded)
    monkeypatch.setattr(graph_stamp.graph, "check", lambda: None)
    monkeypatch.setattr(famous, "compute", compute)
    graph_stamp.graph.observe("build-1")
    assert [famous.payload()["missing"] for _ in range(3)] == [["old"], ["new"], ["new"]]


@pytest.mark.usefixtures("_cold_famous")
def test_a_failed_computation_is_not_cached(monkeypatch):
    import api.deps

    def down(**kwargs):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(api.deps, "bounded_db", down)
    monkeypatch.setattr(graph_stamp.graph, "check", lambda: None)
    with pytest.raises(psycopg.OperationalError):
        famous.payload()
    assert famous.famous_cache.get("famous") is None


@pytest.mark.usefixtures("_cold_famous")
def test_a_recent_failure_fails_fast_and_is_retried_after_its_window(monkeypatch):
    import api.deps

    calls = []

    def down(**kwargs):
        calls.append(1)
        raise psycopg.OperationalError("connection refused")

    now = [1000.0]
    monkeypatch.setattr(famous.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(api.deps, "bounded_db", down)
    monkeypatch.setattr(graph_stamp.graph, "check", lambda: None)
    with pytest.raises(psycopg.OperationalError):
        famous.payload()
    for _ in range(5):  # within the window: no second attempt on the database
        with pytest.raises(famous.FamousUnavailable):
            famous.payload()
    assert len(calls) == 1
    now[0] += famous.FAILURE_TTL_S + 1
    with pytest.raises(psycopg.OperationalError):
        famous.payload()
    assert len(calls) == 2
    # a graph rebuild forgets the failure too
    graph_stamp.graph.observe("build-1")
    graph_stamp.graph.observe("build-2")
    with pytest.raises(psycopg.OperationalError):
        famous.payload()
    assert len(calls) == 3


@pytest.mark.usefixtures("_cold_famous")
def test_requests_queued_behind_a_failed_computation_do_not_repeat_it(monkeypatch):
    import threading

    from fastapi import HTTPException

    import api.deps
    from api.routers import planets

    calls, entered, release = [], threading.Event(), threading.Event()

    def slow_down(**kwargs):
        calls.append(1)
        entered.set()
        release.wait(5)
        raise psycopg.OperationalError("timeout")

    monkeypatch.setattr(api.deps, "bounded_db", slow_down)
    monkeypatch.setattr(graph_stamp.graph, "check", lambda: None)
    codes = []

    def get():  # the route, as the threadpool runs it
        try:
            planets.get_famous_planets()
        except HTTPException as exc:
            codes.append(exc.status_code)

    first = threading.Thread(target=get)
    first.start()
    assert entered.wait(5)
    rest = [threading.Thread(target=get) for _ in range(5)]
    for t in rest:
        t.start()
    release.set()
    for t in [first, *rest]:
        t.join(10)
    assert codes == [503] * 6
    assert len(calls) == 1


def test_the_api_serves_the_payload_and_a_503_without_a_database(monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app

    client = TestClient(app)
    monkeypatch.setattr(famous, "payload", _payload)
    r = client.get("/api/planets/famous")
    assert r.status_code == 200
    assert r.json() == _payload()

    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(famous, "payload", down)
    assert client.get("/api/planets/famous").status_code == 503


_DIST = pathlib.Path(__file__).resolve().parent.parent / "web" / "dist" / "index.html"


@pytest.mark.skipif(  # CI's web job builds it and sets REQUIRE_WEB_DIST: no skipping there
    not _DIST.exists() and not os.environ.get("REQUIRE_WEB_DIST"),
    reason="web/dist/index.html absent; build the web first",
)
def test_served_planets_page(monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app

    client = TestClient(app)
    monkeypatch.setattr(famous, "payload", _payload)
    r = client.get("/planets")
    assert r.status_code == 200
    assert '<a href="/target/Kepler-452%20b">Kepler-452 b</a>' in r.text
    assert _jsonld(r.text)["mainEntity"]["numberOfItems"] == 2

    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(famous, "payload", down)
    r = client.get("/planets")
    assert r.status_code == 200
    assert "<h1>Famous exoplanets: what each archive says</h1>" in r.text
    assert "/target/Kepler-452" not in r.text


# ---- the sitemap -------------------------------------------------------------------------------


def test_the_sitemap_lists_the_planets_page_and_every_famous_planet(monkeypatch):
    @contextlib.contextmanager
    def bounded(**kwargs):
        yield object()

    monkeypatch.setattr(sitemap, "refresh_db", bounded)
    monkeypatch.setattr(sitemap, "sitemap_targets", lambda conn: [{"preferred_id": "TOI-700 d"}])
    monkeypatch.setattr(famous, "compute", lambda conn: _payload())
    paths = sitemap._refresh()
    assert "/planets" in paths
    assert paths.index("/target/Kepler-452%20b") < paths.index("/target/TOI-700%20d")
    assert paths.count("/target/TOI-700%20d") == 1


# ---- the database: the payload from a planted graph -------------------------------------------


@pytest.fixture
def graph(clean_graph):
    clean_graph.row_factory = dict_row
    return clean_graph


def _plant(cur) -> dict[str, int]:
    cur.execute("INSERT INTO ingest_run (source, endpoint, started_at, status) "
                "VALUES ('t', 't', now(), 'ok') RETURNING ingest_run_id")
    run = cur.fetchone()["ingest_run_id"]

    def star(name, tic=None):
        cur.execute("INSERT INTO star (tic_id, canonical_name) VALUES (%s, %s) RETURNING star_id",
                    (tic, name))
        return cur.fetchone()["star_id"]

    def planet(sid, name, disposition, radius=None, period=None):
        cur.execute("INSERT INTO candidate (star_id, canonical_name, disposition, "
                    "planet_radius_re, period_days) VALUES (%s, %s, %s, %s, %s) "
                    "RETURNING candidate_id", (sid, name, disposition, radius, period))
        return cur.fetchone()["candidate_id"]

    def ident(col, eid, id_type, value):
        cur.execute(f"INSERT INTO entity_identifier ({col}, id_type, id_value, source) "
                    "VALUES (%s, %s, %s, 'nea')", (eid, id_type, value))

    def claim(col, eid, attr, value, source, ref=None):
        cur.execute(
            f"INSERT INTO source_assertion ({col}, source_key, attribute, value, source, "
            "source_ref, observed_at, ingest_run_id) VALUES (%s, 'k', %s, %s, %s, %s, now(), %s)",
            (eid, attr, value, source, ref, run),
        )

    k452 = star("Kepler-452")
    b = planet(k452, "Kepler-452 b", "CONFIRMED", 1.63, 384.843)
    ident("candidate_id", b, "name", "Kepler-452 b")
    ident("candidate_id", b, "koi", "K07016.01")
    ident("star_id", k452, "kic", "8311864")
    claim("candidate_id", b, "disposition", "CONFIRMED", "pscomppars")
    claim("candidate_id", b, "disposition", "CANDIDATE", "koi")
    claim("candidate_id", b, "planet_radius_re", "1.63", "pscomppars")
    claim("candidate_id", b, "planet_radius_re", "1.63", "ps", "<a>Jenkins et al. 2015</a>")
    claim("candidate_id", b, "planet_radius_re", "1.5", "ps", "<a>Other et al. 2018</a>")
    claim("candidate_id", b, "planet_radius_re", "1.5", "ps", "<a>Third et al. 2020</a>")
    claim("candidate_id", b, "planet_radius_re", "1.09", "koi")
    toi700 = star("TOI-700", tic=150428135)
    d = planet(toi700, "TOI-700 d", "CONFIRMED", 1.073, 37.42)
    ident("candidate_id", d, "toi", "700.01")
    claim("candidate_id", d, "planet_radius_re", "1.073", "pscomppars")
    claim("candidate_id", d, "planet_radius_re", "1.08", "exofop_toi")
    claim("star_id", toi700, "teff_k", "3480", "pscomppars")
    cur.execute("UPDATE candidate SET disc_facility = 'Kepler' WHERE candidate_id = %s", (b,))
    return {"b": b, "d": d}


@pytest.mark.db
def test_the_famous_payload_from_a_planted_graph(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    listed = (("Kepler-452 b", ("Kepler-452b",)), ("Nowhere-1 b", ("Nowhere b",)),
              ("toi-700 d", ("TOI-700d",)), ("K07016.01", ()))
    data = famous.compute(graph, listed)
    assert data["missing"] == ["Nowhere-1 b"]
    # K07016.01 is Kepler-452 b again: listed once
    assert [p["name"] for p in data["planets"]] == ["Kepler-452 b", "TOI-700 d"]
    k, t = data["planets"]
    assert k == {
        "name": "Kepler-452 b",
        "aliases": ["Kepler-452b"],
        "path": "/target/Kepler-452%20b",
        "host": "Kepler-452",
        "disposition": "CONFIRMED",
        "radius_re": 1.63,
        "radius_qualifier": None,
        "mass_is_minimum": False,
        "period_days": 384.843,
        "disc_facility": "Kepler",
        "sources": ["NASA", "KOI"],
        "conflicts": ["disposition", "planet_radius_re"],
        "radius_range": [1.09, 1.63],
    }
    assert t["path"] == "/target/TOI-700%20d"
    assert t["sources"] == ["NASA", "ExoFOP"]
    assert t["conflicts"] == []  # 1.073 and 1.08 are within the radius threshold
    assert t["radius_range"] == [1.073, 1.08]
    # the batch facts are the single-planet facts
    facts = queries.head_facts_for(graph, [ids["b"], ids["d"]])
    assert facts[ids["b"]] == queries.target_head_facts(graph, "Kepler-452 b")
    assert facts[ids["d"]] == queries.target_head_facts(graph, "700.01")
    # three distinct references behind two distinct per-publication radii
    assert facts[ids["b"]]["ps_references"] == {"planet_radius_re": 3}
    cell = archive_table(facts[ids["b"]])["rows"][1]["cells"]
    assert cell == ["1.63", "1.5 to 1.63 (3 references)", "1.09"]


@pytest.mark.db
def test_the_planets_with_a_name_of_their_own_come_from_the_graph(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
        for column, owner, name in (("candidate_id", ids["d"], "Zorya"),
                                    ("candidate_id", ids["b"], "Lippershey"),
                                    ("candidate_id", ids["b"], "Lipperhey")):
            cur.execute(f"INSERT INTO entity_identifier ({column}, id_type, id_value, source) "
                        "VALUES (%s, 'proper_name', %s, 'nea')", (owner, name))
        cur.execute("INSERT INTO entity_identifier (star_id, id_type, id_value, source) "
                    "SELECT star_id, 'proper_name', 'Lich', 'nea' FROM star "
                    "WHERE canonical_name = 'TOI-700'")
    assert famous.compute(graph, ())["named"] == [
        {"name": "Lipperhey or Lippershey", "planet": "Kepler-452 b", "host": "Kepler-452",
         "host_name": None, "path": "/target/Kepler-452%20b"},
        {"name": "Zorya", "planet": "TOI-700 d", "host": "TOI-700", "host_name": "Lich",
         "path": "/target/TOI-700%20d"},
    ]


@pytest.mark.db
def test_famous_planets_are_in_the_sitemap_targets_at_their_preferred_paths(graph):
    with graph.cursor() as cur:
        _plant(cur)
    data = famous.compute(graph, (("Kepler-452 b", ()), ("TOI-700 d", ())))
    listed = {sitemap.target_path(r["preferred_id"]) for r in queries.sitemap_targets(graph)}
    assert {p["path"] for p in data["planets"]} <= listed


@pytest.mark.db
def test_names_resolve_as_the_resolver_resolves_them(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    names = ["Kepler-452 b", "KEPLER-452 B", "700.01", "TOI-700", "nothing", str(ids["b"])]
    found = queries.resolve_names(graph, names)
    for n in names:
        assert found.get(n) == queries._resolve_candidate_id(graph, n), n
    assert "nothing" not in found
