"""A target page is served with its planet's own head (api/entity_head.py, api/seo.py): a title
that names it and the archives that speak about it, a description from what each source claims,
one canonical per planet whichever identifier the visitor came in by, and JSON-LD.

The pure tests compose heads from planted facts and render them into a small inline shell. The
served-shell tests need ``web/dist/index.html`` and replace the database lookup, so they need no
database. The db-marked tests plant a graph (clean_graph: truncated + rolled back) and read the
facts and the preferred address back through ``api.queries``.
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

from api import entity_head, graph_stamp, queries  # noqa: E402
from api.entity_head import compose, description_for, fmt, title_for  # noqa: E402
from api.queries import ascii_int, preferred_target_id  # noqa: E402
from api.seo import load_routes, render_head  # noqa: E402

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


def _claim(attribute, source, value, canon=None, qualifier=None, set_aside=None):
    return {"attribute": attribute, "source": source, "value": value, "set_aside": set_aside,
            "canonical_disposition": canon, "qualifier": qualifier}


def _facts(**over):
    """TOI-700 d as the graph might hold it: the Archive confirms it, ExoFOP still lists a
    candidate, and the radius differs by more than 10% between them."""
    facts = {
        "eid": 42,
        "preferred_id": "TOI-700 d",
        "name": "TOI-700 d",
        "disposition": "CONFIRMED",
        "period_days": 37.4239,
        "planet_radius_re": 1.073,
        "host": "TOI-700",
        "tic_id": "150428135",
        "teff_k": 3480.0,
        "disc_facility": "Transiting Exoplanet Survey Satellite (TESS)",
        "claims": [
            _claim("disposition", "exofop_toi", "PC", "CANDIDATE"),
            _claim("disposition", "ps", "Published Confirmed", "CONFIRMED"),
            _claim("disposition", "koi", "CONFIRMED", "CONFIRMED"),
            _claim("planet_radius_re", "pscomppars", "1.073"),
            _claim("planet_radius_re", "ps", "1.19"),
            _claim("planet_radius_re", "exofop_toi", "1.32"),
            _claim("teff_k", "pscomppars", "3480"),
        ],
        "identifiers": [
            {"id_type": "name", "id_value": "TOI-700 d", "owner": "candidate"},
            {"id_type": "toi", "id_value": "700.01", "owner": "candidate"},
            {"id_type": "name", "id_value": "TOI-700", "owner": "star"},
            {"id_type": "tic", "id_value": "150428135", "owner": "star"},
        ],
        "qualifiers": {},
        "conflict_attributes": ["disposition", "planet_radius_re"],
    }
    return {**facts, **over}


def _attr(doc: str, tag_match: str, attr: str) -> str | None:
    m = re.search(rf"<[^>]*?{tag_match}[^>]*?>", doc, re.S)
    if m is None:
        return None
    v = re.search(rf'\b{attr}="([^"]*)"', m.group(0))
    return html.unescape(v.group(1)) if v else None


def _jsonld(doc: str) -> dict:
    m = re.search(r'<script type="application/ld\+json" data-route-meta="">(.*?)</script>',
                  doc, re.S)
    return json.loads(m.group(1))


# ---- composing the head ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "text"),
    [(3480.0, "3480"), (37.4239, "37.4"), (1.073, "1.07"), (0.546, "0.546"), (10.0, "10"),
     (2.0, "2"), (0.0004, "0.0004")],
)
def test_fmt_keeps_three_figures_without_exponents(value, text):
    assert fmt(value) == text


def test_the_title_names_the_planet_and_the_archives_that_speak_about_it():
    assert title_for(_facts()) == "TOI-700 d: what NASA, ExoFOP and KOI each say · ExoDossier"
    only_nasa = _facts(claims=[_claim("planet_radius_re", "ps", "1.1")])
    assert title_for(only_nasa) == "TOI-700 d: what NASA says · ExoDossier"
    two = _facts(claims=[_claim("disposition", "koi", "CANDIDATE", "CANDIDATE"),
                         _claim("disposition", "exofop_toi", "PC", "CANDIDATE")])
    assert title_for(two) == "TOI-700 d: what ExoFOP and KOI each say · ExoDossier"
    assert title_for(_facts(claims=[])) == "TOI-700 d · ExoDossier"


def test_the_description_leads_with_the_disagreement_and_says_who_claims_what():
    d = description_for(_facts())
    assert d.startswith("Sources disagree on disposition and radius.")
    assert "ExoFOP: candidate" in d and "the NASA Archive: confirmed" in d
    assert "the Kepler KOI table: confirmed" in d
    # every source's radius, the Archive's two tables folded into one range
    assert "Radius: 1.07 to 1.19 Earth radii (the NASA Archive), 1.32 (ExoFOP)." in d
    assert "Host star TOI-700 (TIC 150428135)." in d
    assert len(d) <= entity_head.DESCRIPTION_MAX
    assert d.endswith(".")


def test_the_description_names_a_teff_conflict_and_each_sources_teff():
    facts = _facts(
        claims=[_claim("teff_k", "pscomppars", "3480"), _claim("teff_k", "exofop_toi", "3800")],
        conflict_attributes=["teff_k"],
    )
    d = description_for(facts)
    assert d.startswith("Sources disagree on Teff.")
    assert "Host Teff: 3480 K (the NASA Archive), 3800 (ExoFOP)." in d


def test_a_planet_with_a_name_of_its_own_is_introduced_by_it():
    facts = _facts()
    facts["identifiers"] = [*facts["identifiers"],
                            {"id_type": "proper_name", "id_value": "Poltergeist",
                             "owner": "candidate"},
                            {"id_type": "proper_name", "id_value": "Lich", "owner": "star"}]
    assert description_for(facts).startswith("Also called Poltergeist. Sources disagree on ")
    assert entity_head.summary_for(facts).startswith(
        "TOI-700 d, also called Poltergeist, is listed as ")
    crosswalk = [line["text"] for line in entity_head.crosswalk(facts)]
    assert {"Also called: Poltergeist", "Host also called: Lich"} <= set(crosswalk)
    ld = entity_head.jsonld_for(facts, "https://x.org/target/a", "https://x.org", "t", "d")
    assert ld["about"]["alternateName"] == ["Poltergeist", "TOI 700.01"]


def test_an_undisputed_planet_gets_its_facts_and_no_disagreement_phrase():
    facts = _facts(claims=[_claim("disposition", "ps", "Published Confirmed", "CONFIRMED")],
                   conflict_attributes=[])
    d = description_for(facts)
    assert "disagree" not in d
    assert d.startswith("Disposition by source: the NASA Archive: confirmed.")
    assert "Orbital period 37.4 days." in d
    assert "Discovery credited to Transiting Exoplanet Survey Satellite (TESS)." in d


# ---- values that are not measurements -------------------------------------------------------


@pytest.mark.parametrize(
    ("attribute", "value", "qualifier", "text"),
    [
        ("planet_radius_re", 1.073, None, "radius of 1.07 Earth radii"),
        ("planet_radius_re", 14.1, "calculated", "estimated radius of 14.1 Earth radii"),
        ("planet_mass_me", 146.0, "msini", "minimum mass of 146 Earth masses"),
        ("planet_mass_me", 3.0, "upper_limit", "mass of less than 3 Earth masses"),
        ("period_days", 5000.0, "lower_limit", "orbital period of more than 5000 days"),
    ],
)
def test_a_value_is_said_as_the_kind_of_number_it_is(attribute, value, qualifier, text):
    assert entity_head.said(attribute, value, qualifier) == text


def test_the_description_gives_the_measured_radius_not_the_archives_estimate():
    claims = [_claim("planet_radius_re", "pscomppars", "13.2", qualifier="calculated"),
              _claim("planet_radius_re", "ps", "21.3")]
    d = description_for(_facts(claims=claims, conflict_attributes=[]))
    assert "Radius: 21.3 Earth radii (the NASA Archive)." in d
    assert "13.2" not in d


def test_the_text_leaves_out_the_claims_that_do_not_count():
    """TRAPPIST-1 b: NASA's own label for one set of values made its table disagree with itself,
    and the Sun's temperature stood in the range of its host's."""
    d = description_for(_facts(
        claims=[_claim("disposition", "ps", "Published Confirmed", "CONFIRMED"),
                _claim("disposition", "ps", "Published Candidate", "CANDIDATE",
                       set_aside="solution_label"),
                _claim("planet_radius_re", "ps", "1.1"),
                _claim("planet_radius_re", "ps", "4283", set_aside="superseded_table"),
                _claim("teff_k", "ps", "2566"), _claim("teff_k", "pscomppars", "2990"),
                _claim("teff_k", "exofop_toi", "5780", set_aside="tess_default")],
        conflict_attributes=["teff_k"]))
    assert "the NASA Archive: confirmed. Radius: 1.1 Earth radii (the NASA Archive)." in d
    assert "Host Teff: 2566 to 2990 K (the NASA Archive)." in d


def test_a_radius_larger_than_the_suns_is_given_with_its_source_when_it_is_the_only_one():
    """Hundreds of false positives are stars, and a star's size is what the KOI table gives them."""
    d = description_for(_facts(conflict_attributes=[], planet_radius_re=412.0, claims=[
        _claim("planet_radius_re", "koi", "412", set_aside="larger_than_sun")]))
    assert "Radius: 412 Earth radii (the Kepler KOI table)." in d


def test_a_planet_only_the_koi_table_lists_says_so_after_its_first_sentence():
    said = {flag: [b.get("text") for b in entity_head.dossier_body(
        _facts(not_in_planet_tables=flag))["blocks"]] for flag in (True, False)}
    assert said[True][1] == entity_head.NOT_IN_PLANET_TABLES
    assert entity_head.NOT_IN_PLANET_TABLES not in said[False]


def test_a_planet_known_by_its_mass_is_described_by_its_mass():
    """A microlensing planet: a mass, no period, and a radius nobody measured."""
    guess = _claim("planet_radius_re", "pscomppars", "2.35", qualifier="calculated")
    facts = _facts(claims=[guess], conflict_attributes=[], planet_radius_re=2.35,
                   planet_mass_me=5.5, qualifiers={"planet_radius_re": "calculated"},
                   period_days=None,
                   disc_facility="OGLE", disc_year=2005, discovery_method="Microlensing",
                   distance_pc=6600.0)
    d = description_for(facts)
    assert "Mass of 5.5 Earth masses." in d
    assert "2.35" not in d and "Orbital period" not in d
    assert "Discovered in 2005 by microlensing, credited to OGLE." in d
    assert "Distance 6600 parsecs (21,500 light-years)." in d


def test_with_no_mass_the_estimated_radius_is_given_and_called_one():
    facts = _facts(claims=[], conflict_attributes=[], planet_radius_re=14.1, planet_mass_me=None,
                   qualifiers={"planet_radius_re": "calculated"})
    assert "Estimated radius of 14.1 Earth radii." in description_for(facts)
    # a mass the Archive worked out from the radius is no better evidence than the radius
    facts = _facts(claims=[], conflict_attributes=[], planet_radius_re=1.5, planet_mass_me=3.6,
                   qualifiers={"planet_radius_re": "upper_limit", "planet_mass_me": "calculated"})
    assert "Radius of less than 1.5 Earth radii." in description_for(facts)


def test_an_orbital_period_that_is_a_limit_says_so():
    facts = _facts(conflict_attributes=[], claims=[], period_days=8000.0,
                   qualifiers={"period_days": "lower_limit"})
    assert "Orbital period more than 8000 days." in description_for(facts)


def test_a_host_temperature_that_is_a_limit_says_so():
    """PSR J1719-1438 is a pulsar: the Archive's 4500 K is a ceiling, not its temperature."""
    facts = _facts(conflict_attributes=[], claims=[], teff_k=4500.0,
                   qualifiers={"teff_k": "upper_limit"})
    assert "Host Teff less than 4500 K." in description_for(facts)


@pytest.mark.parametrize(
    ("facts", "text"),
    [
        ({"disc_facility": "OGLE", "disc_year": 2005, "discovery_method": "Microlensing"},
         "Discovered in 2005 by microlensing, credited to OGLE."),
        ({"disc_facility": "Multiple Observatories", "disc_year": 2017,
          "discovery_method": "Transit"},
         "Discovered in 2017 by transit, credited to several observatories."),
        ({"disc_facility": "Kepler"}, "Discovery credited to Kepler."),
        ({"disc_year": 1995, "discovery_method": "Radial Velocity"},
         "Discovered in 1995 by radial velocity."),
        ({}, None),
    ],
)
def test_who_discovered_it_from_whatever_is_on_record(facts, text):
    assert entity_head.discovered(facts) == text


@pytest.mark.parametrize(
    ("pc", "text"),
    [
        (12.43, "Distance 12.4 parsecs (40.5 light-years)."),
        (552.0, "Distance 552 parsecs (1,800 light-years)."),
        (8500.0, "Distance 8500 parsecs (27,700 light-years)."),
        (None, None),
    ],
)
def test_a_distance_is_given_in_both_units_to_three_figures(pc, text):
    assert entity_head.distance({"distance_pc": pc}) == text


def test_the_description_is_cut_at_a_sentence():
    facts = _facts(disc_facility="X" * 400)
    d = description_for(facts)
    assert len(d) <= entity_head.DESCRIPTION_MAX
    assert "XXXX" not in d and d.endswith(".")


def _d(id_type, value, owner):
    return {"id_type": id_type, "id_value": value, "owner_eid": owner}


@pytest.mark.parametrize(
    ("eid", "name", "owner", "designations", "expected"),
    [
        (7, "TOI-700 d", 7, [_d("toi", "700.01", 7)], "TOI-700 d"),  # the name comes back here
        (7, "Kepler-9 b", 3, [], None),  # the name resolves to another planet first
        (7, "Kepler-9 b", None, [], None),
        (7, "12345", 7, [], None),  # would resolve as a candidate_id
        (7, "a/b", 7, [], None),  # cannot be one path segment
        (7, " padded", 7, [], None),  # the resolver strips
        (7, "star 12", 7, [], None),  # the build's placeholder, not a name
        (7, None, None, [], None),
        # the name is taken: the planet's own designation, TOI before KOI before CTOI
        (7, "Kepler-9 b", 3, [_d("ctoi", "1.01", 7), _d("koi", "K00377.01", 7)], "K00377.01"),
        (7, "Kepler-9 b", 3, [_d("koi", "K00377.01", 7), _d("toi", "9.02", 7),
                              _d("toi", "9.01", 7)], "9.01"),
        # a designation another planet answers to first is no address for this one
        (7, "Kepler-9 b", 3, [_d("toi", "9.01", 3), _d("koi", "K00377.01", 7)], "K00377.01"),
        (7, "Kepler-9 b", 3, [_d("toi", "9.01", 3)], None),
        (7, "Kepler-9 b", 3, [_d("tic", "123", 7)], None),  # a star's id is not the planet's
    ],
)
def test_preferred_target_id_never_falls_back_to_the_renumbered_numeric_id(
    eid, name, owner, designations, expected
):
    assert preferred_target_id(eid, name, owner, designations) == expected


def test_a_planet_with_no_stable_address_canonicalises_to_the_address_asked_for():
    head = compose(_facts(preferred_id=None), ORIGIN, "Kepler-9 b")
    assert head["canonical_path"] == "/target/Kepler-9%20b"
    assert head["jsonld"]["url"] == f"{ORIGIN}/target/Kepler-9%20b"
    assert compose(_facts(preferred_id=None), ORIGIN, " 42 ")["canonical_path"] == "/target/42"


def test_compose_canonicalises_to_the_preferred_address_and_builds_json_ld():
    head = compose(_facts(), ORIGIN)
    assert head["canonical_path"] == "/target/TOI-700%20d"
    ld = head["jsonld"]
    assert ld["url"] == f"{ORIGIN}/target/TOI-700%20d"
    assert ld["isPartOf"] == {"@id": f"{ORIGIN}/#website"}
    assert ld["author"] == {"@id": "https://vibcreates.com/#vib"}
    assert ld["about"]["name"] == "TOI-700 d"
    # the planet's other designations, not its host's
    assert ld["about"]["alternateName"] == ["TOI 700.01"]
    assert ld["about"]["isPartOf"] == {"@type": "Thing", "name": "TOI-700",
                                       "identifier": "TIC 150428135"}
    assert ld["breadcrumb"]["itemListElement"][-1]["item"] == ld["url"]


# ---- rendering it into the shell --------------------------------------------------------------


def test_every_identifier_variant_gets_the_same_canonical_and_the_planets_own_head():
    head = compose(_facts(), ORIGIN)
    for path in ("/target/700.01", "/target/150428135", "/target/42", "/target/TOI-700 d"):
        out, status = render_head(SHELL, path, head=head)
        assert status == 200
        assert _attr(out, 'rel="canonical"', "href") == f"{ORIGIN}/target/TOI-700%20d"
        assert _attr(out, 'property="og:url"', "content") == f"{ORIGIN}/target/TOI-700%20d"
        title = "TOI-700 d: what NASA, ExoFOP and KOI each say · ExoDossier"
        assert re.search(r"<title>(.*?)</title>", out).group(1) == title
        assert _attr(out, 'property="og:title"', "content") == title
        assert _attr(out, 'name="twitter:title"', "content") == title
        assert _attr(out, 'name="description"', "content") == head["description"]
        assert _attr(out, 'name="twitter:description"', "content") == head["description"]
        assert _attr(out, 'name="exo:head-path"', "content") == path
        assert _jsonld(out) == head["jsonld"]
        assert 'name="robots"' not in out
        # the prerendered body is the planet's dossier, headed by its name
        assert "<h1>TOI-700 d</h1>" in out
        assert "<caption>What each archive says</caption>" in out


def test_entity_text_is_escaped_in_attributes_text_and_json_ld():
    evil = '</script><script>alert("x")</script> & <b>'
    head = compose(_facts(name=evil, preferred_id="42", host=evil), ORIGIN)
    out, _ = render_head(SHELL, "/target/42", head=head)
    assert "<script>alert" not in out
    assert "<b>" not in out
    assert _jsonld(out)["about"]["name"] == evil  # still the same text once parsed
    assert html.unescape(re.search(r"<title>(.*?)</title>", out).group(1)).startswith(evil)


def test_a_backslash_in_entity_text_is_written_as_text_not_read_as_a_regex_escape():
    # the head is spliced in with re.sub; a replacement string would read "\x" as a bad
    # escape (a 500) and "\g<0>" as the matched tag
    name = r"Kepler\x b \g<0> \1"
    head = compose(_facts(name=name, preferred_id="42", disc_facility=r"Obs \g<0>", claims=[],
                          conflict_attributes=[]), ORIGIN)
    out, status = render_head(SHELL, "/target/42", head=head)
    assert status == 200
    assert html.unescape(re.search(r"<title>(.*?)</title>", out).group(1)).startswith(name)
    assert _attr(out, 'property="og:title"', "content").startswith(name)
    assert _attr(out, 'name="description"', "content") == head["description"]
    assert r"Obs \g<0>" in head["description"]
    assert _jsonld(out)["about"]["name"] == name


def test_an_id_that_resolves_to_nothing_is_a_404_with_noindex():
    out, status = render_head(SHELL, "/target/nope", missing=True)
    assert status == 404
    assert _attr(out, 'name="robots"', "content") == "noindex"
    assert 'rel="canonical"' not in out and 'name="exo:head-path"' not in out
    assert re.search(r"<title>(.*?)</title>", out).group(1) == "Page not found · ExoDossier"


def test_a_head_never_applies_to_a_path_the_target_route_does_not_match():
    head = compose(_facts(), ORIGIN)
    out, status = render_head(SHELL, "/nope", head=head)
    assert status == 404
    assert "TOI-700 d" not in out and "application/ld+json" not in out


# ---- the cache and the lookup ----------------------------------------------------------------


def test_the_head_cache_expires_and_stays_bounded(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(entity_head.time, "monotonic", lambda: clock[0])
    cache = entity_head.HeadCache(ttl_s=10, max_entries=2)
    cache.put("a", {"v": 1})
    cache.put("b", {"v": 2})
    assert cache.get("a") == {"v": 1}  # a is now the most recent
    cache.put("c", {"v": 3})
    assert cache.get("b") is None and cache.get("a") == {"v": 1}
    clock[0] = 11.0
    assert cache.get("a") is None


@pytest.fixture
def _cold_head_cache():
    entity_head.head_cache.clear()
    graph_stamp.graph.reset()
    yield
    entity_head.head_cache.clear()
    graph_stamp.graph.reset()


@pytest.fixture
def fake_db(monkeypatch):
    """bounded_db replaced by a connection that is never queried, and the graph stamp by a value
    the test sets; ``fake_db.opened`` counts connections."""
    import api.deps

    @contextlib.contextmanager
    def bounded():
        fake_db.opened += 1
        yield object()

    fake_db.opened = 0
    fake_db.stamp = "build-1"
    monkeypatch.setattr(api.deps, "bounded_db", bounded)
    monkeypatch.setattr(queries, "graph_stamp", lambda conn: fake_db.stamp)
    return fake_db


@pytest.mark.usefixtures("_cold_head_cache")
def test_lookup_reads_once_per_identifier_and_remembers_a_miss(monkeypatch, fake_db):
    calls = []

    def facts(conn, ident):
        calls.append(ident)
        return _facts() if ident.strip().lower() == "toi-700 d" else None

    monkeypatch.setattr(queries, "target_head_facts", facts)
    head = entity_head.lookup("TOI-700 d", ORIGIN)
    assert head["canonical_path"] == "/target/TOI-700%20d"
    assert entity_head.lookup(" toi-700 D", ORIGIN) == head  # same key: case and spaces
    assert entity_head.lookup("nope", ORIGIN) is entity_head.MISSING
    assert entity_head.lookup("nope", ORIGIN) is entity_head.MISSING
    assert calls == ["TOI-700 d", "nope"]


@pytest.mark.usefixtures("_cold_head_cache")
def test_a_miss_is_remembered_for_less_long_than_a_head(monkeypatch, fake_db):
    clock = [0.0]
    monkeypatch.setattr(entity_head.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(graph_stamp.time, "monotonic", lambda: clock[0])
    calls = []

    def facts(conn, ident):
        calls.append(ident)
        return _facts() if ident == "TOI-700 d" else None

    monkeypatch.setattr(queries, "target_head_facts", facts)
    entity_head.lookup("TOI-700 d", ORIGIN)
    entity_head.lookup("9999.01", ORIGIN)
    clock[0] = entity_head.MISSING_TTL_S + 1
    entity_head.lookup("TOI-700 d", ORIGIN)
    entity_head.lookup("9999.01", ORIGIN)
    assert calls == ["TOI-700 d", "9999.01", "9999.01"]


@pytest.mark.usefixtures("_cold_head_cache")
def test_a_graph_rebuild_drops_every_cached_head(monkeypatch, fake_db):
    # after a rebuild the numeric id 42 is another planet: its old head must not outlive it
    clock = [0.0]
    monkeypatch.setattr(graph_stamp.time, "monotonic", lambda: clock[0])
    planets = {"42": _facts()}
    monkeypatch.setattr(queries, "target_head_facts", lambda conn, ident: planets[ident])
    assert entity_head.lookup("42", ORIGIN)["canonical_path"] == "/target/TOI-700%20d"

    planets["42"] = _facts(name="Kepler-9 b", preferred_id="Kepler-9 b")
    fake_db.stamp = "build-2"
    clock[0] = graph_stamp.CHECK_S - 1  # not yet checked again: the cached head stands
    assert entity_head.lookup("42", ORIGIN)["canonical_path"] == "/target/TOI-700%20d"
    clock[0] = graph_stamp.CHECK_S + 1
    assert entity_head.lookup("42", ORIGIN)["canonical_path"] == "/target/Kepler-9%20b"


@pytest.mark.usefixtures("_cold_head_cache")
def test_a_head_read_before_a_rebuild_is_not_kept_after_it(monkeypatch, fake_db):
    """The rebuild waits for no reader: a lookup under way when it commits still reads the graph
    from before, and another request may notice the rebuild before that lookup is done."""
    planets = {"42": _facts()}

    def facts(conn, ident):
        read = planets[ident]
        if read["name"] == "TOI-700 d":
            planets["42"] = _facts(name="Kepler-9 b", preferred_id="Kepler-9 b")
            graph_stamp.graph.observe("build-2")
        return read

    monkeypatch.setattr(queries, "target_head_facts", facts)
    assert entity_head.lookup("42", ORIGIN)["canonical_path"] == "/target/TOI-700%20d"
    assert entity_head.lookup("42", ORIGIN)["canonical_path"] == "/target/Kepler-9%20b"


@pytest.mark.usefixtures("_cold_head_cache")
def test_lookup_without_a_database_serves_the_generic_head_and_caches_nothing(monkeypatch):
    import api.deps

    def down(**kwargs):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(api.deps, "get_conn", down)
    assert entity_head.lookup("TOI-700 d", ORIGIN) is None
    assert entity_head.head_cache.get("toi-700 d") is None


@pytest.mark.usefixtures("_cold_head_cache")
def test_lookup_gives_up_on_a_locked_graph_and_keeps_what_it_had(monkeypatch, fake_db):
    # a migration can lock a table until it commits; bounded_db's lock_timeout turns the wait into
    # an error, and a head cached before it is still served
    clock = [0.0]
    monkeypatch.setattr(graph_stamp.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(queries, "target_head_facts", lambda conn, ident: _facts())
    head = entity_head.lookup("TOI-700 d", ORIGIN)

    def locked(conn):
        raise psycopg.errors.LockNotAvailable("canceling statement due to lock timeout")

    monkeypatch.setattr(queries, "graph_stamp", locked)
    monkeypatch.setattr(queries, "target_head_facts", locked)
    clock[0] = graph_stamp.CHECK_S + 1
    assert entity_head.lookup("TOI-700 d", ORIGIN) == head
    assert entity_head.lookup("TOI-700 e", ORIGIN) is None  # nothing cached: the generic head


# ---- served: the built shell, the lookup replaced ---------------------------------------------

_DIST = pathlib.Path(__file__).resolve().parent.parent / "web" / "dist" / "index.html"


@pytest.mark.skipif(  # CI's web job builds it and sets REQUIRE_WEB_DIST: no skipping there
    not _DIST.exists() and not os.environ.get("REQUIRE_WEB_DIST"),
    reason="web/dist/index.html absent; build the web first",
)
def test_served_target_heads(monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app

    head = compose(_facts(), ORIGIN)
    answers = {"700.01": head, "nope": entity_head.MISSING, "down": None}
    monkeypatch.setattr(entity_head, "lookup", lambda ident, origin: answers[ident])
    client = TestClient(app)

    r = client.get("/target/700.01")
    assert r.status_code == 200
    assert _attr(r.text, 'rel="canonical"', "href") == f"{ORIGIN}/target/TOI-700%20d"
    assert _jsonld(r.text)["about"]["name"] == "TOI-700 d"
    assert r.headers.get("cache-control") == "no-cache"

    r = client.get("/target/nope")
    assert r.status_code == 404
    assert _attr(r.text, 'name="robots"', "content") == "noindex"

    # no database: the route's generic head, as before this existed
    r = client.get("/target/down")
    assert r.status_code == 200
    assert re.search(r"<title>(.*?)</title>", r.text).group(1) == "Target · ExoDossier"
    assert _attr(r.text, 'rel="canonical"', "href") == f"{ORIGIN}/target/down"


# ---- the database: facts and preferred addresses from a planted graph -------------------------


@pytest.fixture
def graph(clean_graph):
    clean_graph.row_factory = dict_row
    return clean_graph


def _run(cur) -> int:
    cur.execute(
        "INSERT INTO ingest_run (source, endpoint, started_at, status) "
        "VALUES ('t', 't', now(), 'ok') RETURNING ingest_run_id"
    )
    return cur.fetchone()["ingest_run_id"]


def _star(cur, name, tic=None, teff=None) -> int:
    cur.execute("INSERT INTO star (tic_id, canonical_name, teff_k) VALUES (%s, %s, %s) "
                "RETURNING star_id", (tic, name, teff))
    return cur.fetchone()["star_id"]


def _candidate(cur, star, name, disposition=None) -> int:
    cur.execute("INSERT INTO candidate (star_id, canonical_name, disposition) VALUES (%s, %s, %s) "
                "RETURNING candidate_id", (star, name, disposition))
    return cur.fetchone()["candidate_id"]


def _ident(cur, col, eid, id_type, value, source="nea"):
    cur.execute(f"INSERT INTO entity_identifier ({col}, id_type, id_value, source) "
                "VALUES (%s, %s, %s, %s)", (eid, id_type, value, source))


def _assert(cur, run, col, eid, attr, value, source):
    cur.execute(
        f"INSERT INTO source_assertion ({col}, source_key, attribute, value, source, observed_at, "
        "ingest_run_id) VALUES (%s, 'k', %s, %s, %s, now(), %s)",
        (eid, attr, value, source, run),
    )


def _plant(cur) -> dict[str, int]:
    run = _run(cur)
    toi700 = _star(cur, "TOI-700", tic=150428135, teff=3480)
    _ident(cur, "star_id", toi700, "tic", "150428135", "exofop")
    d = _candidate(cur, toi700, "TOI-700 d", "CONFIRMED")
    _ident(cur, "candidate_id", d, "toi", "700.01", "exofop")
    _ident(cur, "candidate_id", d, "name", "TOI-700 d")
    for attr, value, source in (
        ("disposition", "PC", "exofop_toi"),
        ("disposition", "Published Confirmed", "ps"),
        ("planet_radius_re", "1.073", "pscomppars"),
        ("planet_radius_re", "1.32", "exofop_toi"),
    ):
        _assert(cur, run, "candidate_id", d, attr, value, source)
    _assert(cur, run, "star_id", toi700, "teff_k", "3480", "pscomppars")
    cur.execute("UPDATE candidate SET disc_facility = %s, qualifiers = %s WHERE candidate_id = %s",
                ("Transiting Exoplanet Survey Satellite (TESS)",
                 json.dumps({"planet_mass_me": "msini"}), d))
    cur.execute("UPDATE star SET qualifiers = %s WHERE star_id = %s",
                (json.dumps({"teff_k": "upper_limit"}), toi700))
    # an undisputed confirmed planet, a thin candidate, a confirmed planet known only by its TOI
    e = _candidate(cur, toi700, "TOI-700 e", "CONFIRMED")
    thin = _candidate(cur, toi700, "TOI 700.05", "CANDIDATE")
    bare = _candidate(cur, toi700, "TOI 700.06", "CONFIRMED")
    # a host whose Teff the archives dispute: its first planet carries the host's page
    hot = _star(cur, "HD 1", tic=1, teff=5000)
    hot_b = _candidate(cur, hot, "TOI 9001.01", "CANDIDATE")
    _assert(cur, run, "star_id", hot, "teff_k", "5000", "pscomppars")
    _assert(cur, run, "star_id", hot, "teff_k", "6000", "exofop_toi")
    # Kepler-9 three times with no TIC to anchor any: three planets named "Kepler-9 b", and the
    # name resolves to the first. The second has a KOI of its own to be addressed by; the third
    # has nothing that survives a rebuild (its numeric id does not)
    k1 = _candidate(cur, _star(cur, "Kepler-9"), "Kepler-9 b", "CONFIRMED")
    k2 = _candidate(cur, _star(cur, "Kepler-9"), "Kepler-9 b", "CONFIRMED")
    _ident(cur, "candidate_id", k2, "koi", "K00377.01")
    k3 = _candidate(cur, _star(cur, "Kepler-9"), "Kepler-9 b", "CONFIRMED")
    return {"d": d, "e": e, "thin": thin, "bare": bare, "hot_b": hot_b, "k1": k1, "k2": k2,
            "k3": k3}


@pytest.mark.db
def test_target_head_facts_from_any_identifier(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    for ident in ("TOI-700 d", "toi-700 d", "700.01", str(ids["d"]), "150428135"):
        facts = queries.target_head_facts(graph, ident)
        assert facts["eid"] == ids["d"], ident
        assert facts["preferred_id"] == "TOI-700 d"
    assert facts["conflict_attributes"] == ["disposition", "planet_radius_re"]
    assert facts["disc_facility"] == "Transiting Exoplanet Survey Satellite (TESS)"
    assert (facts["host"], facts["tic_id"], facts["teff_k"]) == ("TOI-700", "150428135", 3480.0)
    assert {(c["source"], c["canonical_disposition"]) for c in facts["claims"]
            if c["attribute"] == "disposition"} == {("exofop_toi", "CANDIDATE"),
                                                     ("ps", "CONFIRMED")}
    assert {"id_type": "toi", "id_value": "700.01", "owner": "candidate"} in facts["identifiers"]
    # what the planet's values and its host's are, when they are not measurements, in one place
    assert facts["qualifiers"] == {"planet_mass_me": "msini", "teff_k": "upper_limit"}
    head = compose(facts, ORIGIN)
    assert head["title"] == "TOI-700 d: what NASA and ExoFOP each say · ExoDossier"
    assert head["description"].startswith("Sources disagree on disposition and radius.")
    assert queries.target_head_facts(graph, "nothing-here") is None


@pytest.mark.db
@pytest.mark.usefixtures("_cold_head_cache")
def test_a_page_whose_address_has_a_nul_character_is_not_found():
    """It got the head that stands in while the database is down, and with it a 200."""
    assert entity_head.lookup("TOI-700\0", ORIGIN) is entity_head.MISSING


@pytest.mark.db
def test_the_head_agrees_with_the_dossier_on_conflicts(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    for key in ("d", "hot_b", "e"):
        facts = queries.target_head_facts(graph, str(ids[key]))
        dossier = queries.resolve_target(graph, str(ids[key]))
        assert sorted(facts["conflict_attributes"]) == sorted(dossier["conflict_attributes"])


@pytest.mark.db
def test_a_name_another_planet_answers_to_falls_back_to_a_designation_never_the_numeric_id(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    first = queries.target_head_facts(graph, str(ids["k1"]))
    second = queries.target_head_facts(graph, str(ids["k2"]))
    third = queries.target_head_facts(graph, str(ids["k3"]))
    assert first["preferred_id"] == "Kepler-9 b"
    assert second["preferred_id"] == "K00377.01"
    assert third["preferred_id"] is None
    # each canonical resolves back to its own planet; the third canonicalises to itself
    assert queries.target_head_facts(graph, first["preferred_id"])["eid"] == ids["k1"]
    assert queries.target_head_facts(graph, second["preferred_id"])["eid"] == ids["k2"]
    assert compose(third, ORIGIN, str(ids["k3"]))["canonical_path"] == f"/target/{ids['k3']}"


@pytest.mark.db
def test_canonicals_survive_a_rebuild_that_renumbers_every_planet(graph):
    def addresses() -> list[tuple]:
        """(planet name, host, its designations, the address its pages canonicalise to), for
        every planet; twins share the first three, so this is a sorted list, not a mapping"""
        out = []
        with graph.cursor() as cur:
            cur.execute("SELECT candidate_id FROM candidate")
            eids = [r["candidate_id"] for r in cur.fetchall()]
        for eid in eids:
            facts = queries.target_head_facts(graph, str(eid))
            if facts["eid"] != eid:
                continue  # a pooled twin: its representative speaks for it
            own = tuple(sorted(i["id_value"] for i in facts["identifiers"]
                               if i["owner"] == "candidate" and i["id_type"] != "name"))
            out.append((facts["name"], facts["host"], own, facts["preferred_id"]))
        return sorted(out, key=repr)

    with graph.cursor() as cur:
        _plant(cur)
    before = addresses()
    assert queries.graph_stamp(graph) is not None
    stamp = queries.graph_stamp(graph)
    # the nightly rebuild: everything truncated and renumbered, and tonight one more planet
    # comes first, so every candidate_id now names a different planet than it did
    with graph.cursor() as cur:
        cur.execute("TRUNCATE merge_log, source_assertion, entity_identifier, candidate, star "
                    "RESTART IDENTITY CASCADE")
        _candidate(cur, _star(cur, "New-1"), "New-1 b", "CANDIDATE")
        _plant(cur)
    after = addresses()
    after.remove(("New-1 b", "New-1", (), "New-1 b"))
    assert after == before
    assert all(a[-1] is None or ascii_int(a[-1]) is None for a in after)
    assert queries.graph_stamp(graph) != stamp


@pytest.mark.db
def test_sitemap_targets_keep_substantive_pages_only(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    rows = {r["eid"]: r for r in queries.sitemap_targets(graph)}
    assert rows[ids["d"]] == {"eid": ids["d"], "preferred_id": "TOI-700 d", "name": "TOI-700 d",
                              "reason": "conflict"}
    assert rows[ids["e"]]["reason"] == "confirmed"
    assert rows[ids["hot_b"]]["reason"] == "conflict"  # through its host's Teff
    assert rows[ids["k1"]]["preferred_id"] == "Kepler-9 b"
    assert rows[ids["k2"]]["preferred_id"] == "K00377.01"
    assert ids["k3"] not in rows  # no address that survives a rebuild
    assert ids["thin"] not in rows and ids["bare"] not in rows
    # every listed address is the canonical its page declares
    for eid, row in rows.items():
        assert queries.target_head_facts(graph, row["preferred_id"])["eid"] == eid
