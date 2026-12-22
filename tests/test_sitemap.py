"""/robots.txt and /sitemap.xml are served by the app, from the route table's origin, and list the
static sections plus the substantive target pages at their preferred addresses
(api/routers/sitemap.py).

Pure: the renderers take plain values, and the served tests replace the one database read
(``api.queries.sitemap_targets``) and reset the memo around each test. Which planets qualify is
tested against a planted graph in tests/test_entity_head.py.
"""

import time
import warnings
import xml.etree.ElementTree as ET

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import psycopg  # noqa: E402
import pytest  # noqa: E402

from api.routers import sitemap  # noqa: E402
from api.seo import load_routes  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")

ORIGIN = load_routes()["site"]["origin"]
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def _locs(body: str, tag: str = "url") -> list[str]:
    root = ET.fromstring(body)
    return [e.text for e in root.findall(f"s:{tag}/s:loc", NS)]


def test_static_paths_are_the_indexable_sections():
    assert sitemap.static_paths() == [
        "/", "/search", "/conflicts", "/papers", "/planets", "/roman", "/lightcurves", "/followup",
        "/about",
    ]


def test_all_paths_puts_sections_first_and_each_planet_once_at_its_preferred_address():
    targets = [
        {"preferred_id": "TOI-700 d"},
        {"preferred_id": "Teegarden's Star b"},
        {"preferred_id": "TOI-700 d"},
        {"preferred_id": "123"},
    ]
    paths = sitemap.all_paths(targets)
    assert paths[: len(sitemap.static_paths())] == sitemap.static_paths()
    assert paths[len(sitemap.static_paths()):] == [
        "/target/TOI-700%20d", "/target/Teegarden's%20Star%20b", "/target/123",
    ]


def test_chunks_split_at_the_limit():
    assert sitemap.chunks([]) == [[]]
    assert sitemap.chunks(list("abcde"), size=2) == [["a", "b"], ["c", "d"], ["e"]]
    assert sitemap.CHUNK == 45_000


def test_the_urlset_is_valid_xml_with_escaped_locations():
    body = sitemap.render_urlset("https://x.example", ["/", "/target/a&b<c"])
    assert _locs(body) == ["https://x.example/", "https://x.example/target/a&b<c"]
    assert "&amp;" in body and "&lt;" in body


def test_the_index_names_each_chunk():
    body = sitemap.render_index("https://x.example", 3)
    assert _locs(body, "sitemap") == [
        "https://x.example/sitemap-1.xml",
        "https://x.example/sitemap-2.xml",
        "https://x.example/sitemap-3.xml",
    ]


def test_robots_allows_everything_and_points_at_the_sitemap():
    text = sitemap.render_robots("https://x.example")
    assert text.splitlines() == [
        "User-agent: *", "Allow: /", "", "Sitemap: https://x.example/sitemap.xml",
    ]


# ---- served ----------------------------------------------------------------------------------


@pytest.fixture
def crawler(monkeypatch):
    """The app with the sitemap's database read replaced by a counter over planted rows."""
    from fastapi.testclient import TestClient

    from api.main import app

    calls = []

    def fake_refresh():
        calls.append(1)
        return sitemap.all_paths(fake_refresh.targets)

    fake_refresh.targets = [{"preferred_id": "TOI-700 d"}, {"preferred_id": "Kepler-9 b"}]
    sitemap.sitemap_cache.reset()
    monkeypatch.setattr(sitemap.sitemap_cache, "_refresh", fake_refresh)
    monkeypatch.setattr(sitemap, "_refresh", fake_refresh)
    monkeypatch.setattr(sitemap.graph_stamp.graph, "check", lambda: None)
    test_client = TestClient(app)
    test_client.calls = calls
    test_client.refresh = fake_refresh
    yield test_client
    sitemap.sitemap_cache.reset()


def test_served_robots_txt(crawler):
    r = crawler.get("/robots.txt")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert f"Sitemap: {ORIGIN}/sitemap.xml" in r.text


def test_served_sitemap_is_one_urlset_and_is_memoised(crawler):
    r = crawler.get("/sitemap.xml")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/xml")
    assert "max-age" in r.headers["cache-control"]
    locs = _locs(r.text)
    assert locs[0] == f"{ORIGIN}/"
    assert locs[-2:] == [f"{ORIGIN}/target/TOI-700%20d", f"{ORIGIN}/target/Kepler-9%20b"]
    crawler.get("/sitemap.xml")
    assert len(crawler.calls) == 1
    # one urlset: there are no numbered chunks to ask for
    assert crawler.get("/sitemap-1.xml").status_code == 404


def test_served_sitemap_becomes_an_index_past_the_chunk_size(crawler, monkeypatch):
    monkeypatch.setattr(sitemap, "CHUNK", 4)
    r = crawler.get("/sitemap.xml")
    n_paths = len(sitemap.static_paths()) + 2
    n_chunks = -(-n_paths // 4)
    assert _locs(r.text, "sitemap") == [f"{ORIGIN}/sitemap-{i}.xml" for i in range(1, n_chunks + 1)]
    pages = [_locs(crawler.get(f"/sitemap-{i}.xml").text) for i in range(1, n_chunks + 1)]
    assert all(len(p) <= 4 for p in pages)
    assert [loc for p in pages for loc in p][-1] == f"{ORIGIN}/target/Kepler-9%20b"
    assert crawler.get(f"/sitemap-{n_chunks + 1}.xml").status_code == 404
    assert crawler.get("/sitemap-0.xml").status_code == 404


def test_served_sitemap_without_a_database_lists_the_sections_and_remembers_nothing(
    crawler, monkeypatch
):
    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(sitemap, "_refresh", down)
    r = crawler.get("/sitemap.xml")
    assert r.status_code == 200
    assert _locs(r.text) == [f"{ORIGIN}{p}" for p in sitemap.static_paths()]
    assert sitemap.sitemap_cache.value is None
    # the outage's partial list must not be kept by a crawler or a proxy
    assert r.headers["cache-control"] == "no-store"


def test_a_graph_rebuild_refreshes_the_sitemap_in_the_background(crawler):
    assert len(_locs(crawler.get("/sitemap.xml").text)) == len(sitemap.static_paths()) + 2
    crawler.refresh.targets = [{"preferred_id": "TOI-700 d"}]
    stamp = sitemap.graph_stamp.GraphStamp()
    stamp.on_change(sitemap.sitemap_cache.expire)
    stamp.observe("build-1")
    stamp.observe("build-2")
    # the previous list is served while one background refresh runs
    r = crawler.get("/sitemap.xml")
    assert len(_locs(r.text)) == len(sitemap.static_paths()) + 2
    for _ in range(200):
        if not sitemap.sitemap_cache.refreshing and len(crawler.calls) == 2:
            break
        time.sleep(0.01)
    assert len(_locs(crawler.get("/sitemap.xml").text)) == len(sitemap.static_paths()) + 1
