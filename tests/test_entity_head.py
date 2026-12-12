"""A target page is served with its planet's own head (api/entity_head.py, api/seo.py): a title
that names it and the archives that speak about it, a description from what each source claims,
one canonical per planet whichever identifier the visitor came in by, and JSON-LD.

The pure tests compose heads from planted facts and render them into a small inline shell. The
served-shell tests need ``web/dist/index.html`` and replace the database lookup, so they need no
database. The db-marked tests plant a graph (clean_graph: truncated + rolled back) and read the
facts and the preferred address back through ``api.queries``.
"""

import html
import json
import pathlib
import re
import warnings

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from api import entity_head, queries  # noqa: E402
from api.entity_head import compose, description_for, fmt, title_for  # noqa: E402
from api.queries import preferred_target_id  # noqa: E402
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


def _claim(attribute, source, value, canon=None):
    return {"attribute": attribute, "source": source, "value": value,
            "canonical_disposition": canon}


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
    assert "Radius: 1.07–1.19 Earth radii (the NASA Archive), 1.32 (ExoFOP)." in d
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


def test_an_undisputed_planet_gets_its_facts_and_no_disagreement_phrase():
    facts = _facts(claims=[_claim("disposition", "ps", "Published Confirmed", "CONFIRMED")],
                   conflict_attributes=[])
    d = description_for(facts)
    assert "disagree" not in d
    assert d.startswith("Disposition by source: the NASA Archive: confirmed.")
    assert "Orbital period 37.4 days." in d
    assert "Discovered by Transiting Exoplanet Survey Satellite (TESS)." in d


def test_the_description_is_cut_at_a_sentence():
    facts = _facts(disc_facility="X" * 400)
    d = description_for(facts)
    assert len(d) <= entity_head.DESCRIPTION_MAX
    assert "XXXX" not in d and d.endswith(".")


@pytest.mark.parametrize(
    ("eid", "name", "owner", "expected"),
    [
        (7, "TOI-700 d", 7, "TOI-700 d"),  # the name comes back to this planet
        (7, "Kepler-9 b", 3, "7"),  # the name resolves to another planet first
        (7, "Kepler-9 b", None, "7"),
        (7, "12345", 7, "7"),  # would resolve as a candidate_id
        (7, "a/b", 7, "7"),  # cannot be one path segment
        (7, " padded", 7, "7"),  # the resolver strips
        (7, "star 12", 7, "7"),  # the build's placeholder, not a name
        (7, None, None, "7"),
    ],
)
def test_preferred_target_id(eid, name, owner, expected):
    assert preferred_target_id(eid, name, owner) == expected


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
        # the prerendered body carries the planet's heading too
        assert "<h1>TOI-700 d: what NASA, ExoFOP and KOI each say</h1>" in out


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
    yield
    entity_head.head_cache.clear()


@pytest.mark.usefixtures("_cold_head_cache")
def test_lookup_reads_once_per_identifier_and_remembers_a_miss(monkeypatch):
    import api.deps

    calls = []

    class _Conn:
        def close(self):
            pass

    monkeypatch.setattr(api.deps, "get_conn", lambda: _Conn())

    def facts(conn, ident):
        calls.append(ident)
        return _facts() if ident.strip().lower() == "toi-700 d" else None

    monkeypatch.setattr(queries, "target_head_facts", facts)
    head = entity_head.lookup("TOI-700 d", ORIGIN)
    assert head["canonical_path"] == "/target/TOI-700%20d"
    assert entity_head.lookup(" toi-700 D", ORIGIN) is head  # same key: case and spaces
    assert entity_head.lookup("nope", ORIGIN) is entity_head.MISSING
    assert entity_head.lookup("nope", ORIGIN) is entity_head.MISSING
    assert calls == ["TOI-700 d", "nope"]


@pytest.mark.usefixtures("_cold_head_cache")
def test_lookup_without_a_database_serves_the_generic_head_and_caches_nothing(monkeypatch):
    import api.deps

    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(api.deps, "get_conn", down)
    assert entity_head.lookup("TOI-700 d", ORIGIN) is None
    assert entity_head.head_cache.get("toi-700 d") is None


# ---- served: the built shell, the lookup replaced ---------------------------------------------

_DIST = pathlib.Path(__file__).resolve().parent.parent / "web" / "dist" / "index.html"


@pytest.mark.skipif(not _DIST.exists(), reason="web/dist/index.html absent; build the web first")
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
    cur.execute("INSERT INTO raw_pscomppars (pl_name, disc_facility, ingest_run_id) "
                "VALUES ('TOI-700 d', 'Transiting Exoplanet Survey Satellite (TESS)', %s)", (run,))
    # an undisputed confirmed planet, a thin candidate, a confirmed planet known only by its TOI
    e = _candidate(cur, toi700, "TOI-700 e", "CONFIRMED")
    thin = _candidate(cur, toi700, "TOI 700.05", "CANDIDATE")
    bare = _candidate(cur, toi700, "TOI 700.06", "CONFIRMED")
    # a host whose Teff the archives dispute: its first planet carries the host's page
    hot = _star(cur, "HD 1", tic=1, teff=5000)
    hot_b = _candidate(cur, hot, "TOI 9001.01", "CANDIDATE")
    _assert(cur, run, "star_id", hot, "teff_k", "5000", "pscomppars")
    _assert(cur, run, "star_id", hot, "teff_k", "6000", "exofop_toi")
    # Kepler-9 twice with no TIC to anchor either: two planets named "Kepler-9 b", and the name
    # resolves to the first, so the second canonicalises to its numeric id
    k1 = _candidate(cur, _star(cur, "Kepler-9"), "Kepler-9 b", "CONFIRMED")
    k2 = _candidate(cur, _star(cur, "Kepler-9"), "Kepler-9 b", "CONFIRMED")
    return {"d": d, "e": e, "thin": thin, "bare": bare, "hot_b": hot_b, "k1": k1, "k2": k2}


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
    head = compose(facts, ORIGIN)
    assert head["title"] == "TOI-700 d: what NASA and ExoFOP each say · ExoDossier"
    assert head["description"].startswith("Sources disagree on disposition and radius.")
    assert queries.target_head_facts(graph, "nothing-here") is None


@pytest.mark.db
def test_the_head_agrees_with_the_dossier_on_conflicts(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    for key in ("d", "hot_b", "e"):
        facts = queries.target_head_facts(graph, str(ids[key]))
        dossier = queries.resolve_target(graph, str(ids[key]))
        assert sorted(facts["conflict_attributes"]) == sorted(dossier["conflict_attributes"])


@pytest.mark.db
def test_a_name_another_planet_answers_to_canonicalises_to_the_numeric_id(graph):
    with graph.cursor() as cur:
        ids = _plant(cur)
    first = queries.target_head_facts(graph, str(ids["k1"]))
    second = queries.target_head_facts(graph, str(ids["k2"]))
    assert first["preferred_id"] == "Kepler-9 b"
    assert second["preferred_id"] == str(ids["k2"])
    # and each canonical resolves back to its own planet
    assert queries.target_head_facts(graph, first["preferred_id"])["eid"] == ids["k1"]
    assert queries.target_head_facts(graph, second["preferred_id"])["eid"] == ids["k2"]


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
    assert rows[ids["k2"]]["preferred_id"] == str(ids["k2"])
    assert ids["thin"] not in rows and ids["bare"] not in rows
    # every listed address is the canonical its page declares
    for eid, row in rows.items():
        assert queries.target_head_facts(graph, row["preferred_id"])["eid"] == eid
