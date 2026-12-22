"""Conflict-corpus tests + known-data spot checks.

Pins the headline conflict findings the whole product is built to surface:
  * A known disposition-conflict target (Kepler-1517 b) shows FALSE_POSITIVE vs CONFIRMED.
  * TRAPPIST-1's temperature is not in dispute: the 5780 K of the TOI lists is a default.
Read-only; requires a reachable ``exo`` database.
"""

import warnings

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402

# Every test needs the database; the spot checks on the populated corpus carry the graph mark
# individually, so the input-validation and static-list contracts still run on an empty graph.
pytestmark = [
    pytest.mark.db,
    pytest.mark.filterwarnings(r"ignore:Using `httpx`"),
]

client = TestClient(app)


def _conflict_counts() -> dict:
    return client.get("/api/stats").json()["conflicts"]


@pytest.mark.graph
def test_stats_conflict_counts_are_the_list_totals():
    """The headline counts and the corpus they link to are the same query, so they agree — on
    whatever graph the nightly rebuild produced (the numbers drift as the catalogs refresh)."""
    counts = _conflict_counts()
    for ctype in ("disposition", "radius", "period", "teff"):
        total = client.get("/api/conflicts", params={"type": ctype, "limit": 1}).json()["total"]
        assert counts[ctype] == total > 0, ctype
    assert 0 < counts["disposition_dramatic"] <= counts["disposition"]


@pytest.mark.graph
def test_disposition_list_puts_dramatic_first():
    counts = _conflict_counts()
    n_dramatic = counts["disposition_dramatic"]
    r = client.get("/api/conflicts", params={"type": "disposition", "limit": n_dramatic + 2})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == counts["disposition"]
    flags = [row["dramatic"] for row in body["rows"]]
    assert flags == [True] * n_dramatic + [False] * (len(flags) - n_dramatic)
    # the flagship FALSE POSITIVE vs CONFIRMED cases the product was built around. Kepler-404 b was
    # a third until its record gave back K02768.03, the false positive of another KOI number.
    dramatic = {row["target"] for row in body["rows"][:n_dramatic]}
    assert {"Kepler-1517 b", "TOI-1836 c"} <= dramatic
    assert "Kepler-404 b" not in dramatic


@pytest.mark.graph
def test_known_disposition_conflict_fp_vs_confirmed():
    """Kepler-1517 b: one catalog says FALSE_POSITIVE, another CONFIRMED — the headline case."""
    t = client.get("/api/target/Kepler-1517 b").json()
    disp = next(a for a in t["attributes"] if a["attribute"] == "disposition")
    assert disp["conflict"] is True
    canon = {a["source"]: a["canonical_disposition"] for a in disp["assertions"]
             if a["canonical_disposition"]}
    # the TESS team's verdict arrives in two copies; a graph built without ExoFOP has the one
    assert "nea_toi" in canon
    assert {canon.get("exofop_toi", "FALSE_POSITIVE"), canon["nea_toi"]} == {"FALSE_POSITIVE"}
    assert canon.get("pscomppars") == "CONFIRMED"
    assert canon.get("koi") == "CONFIRMED"


@pytest.mark.graph
def test_a_default_is_shown_on_trappist1_and_disputes_nothing():
    """TRAPPIST-1: the TOI catalogs list the solar-default 5780 K, ps/pscomppars ~2560 K."""
    t = client.get("/api/target/TRAPPIST-1 b").json()
    teff = next(a for a in t["attributes"] if a["attribute"] == "teff_k")
    assert teff["level"] == "star"
    default = {float(a["value"]) for a in teff["assertions"] if a["set_aside"] == "tess_default"}
    measured = {float(a["value"]) for a in teff["assertions"] if a["set_aside"] is None}
    assert default == {5780}
    assert 2400 < min(measured) <= max(measured) < 2700  # a cool dwarf, by every paper
    assert teff["conflict"] is False
    assert "teff_k" not in t["conflict_attributes"]


@pytest.mark.graph
def test_teff_conflict_list_links_to_targets_and_leaves_defaults_out():
    r = client.get("/api/conflicts", params={"type": "teff", "limit": 50})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == _conflict_counts()["teff"]
    assert "TRAPPIST-1" not in {row["host"] for row in body["rows"]}
    first = body["rows"][0]
    assert first["spread_pct"] > 5 and len(first["by_source"]) >= 2
    t = client.get(f"/api/target/{first['candidate_id']}").json()  # deep-links to a target
    assert (t["candidate"]["name"], t["star"]["name"]) == (first["target"], first["host"])
    assert "teff_k" in t["conflict_attributes"]


@pytest.mark.graph
def test_radius_list_sorted_by_spread_desc_with_provenance():
    r = client.get("/api/conflicts", params={"type": "radius", "limit": 10})
    body = r.json()
    assert body["total"] == _conflict_counts()["radius"]
    spreads = [row["spread_pct"] for row in body["rows"]]
    assert spreads == sorted(spreads, reverse=True)
    first = body["rows"][0]
    assert first["attribute"] == "planet_radius_re"
    assert first["by_source"]  # per-source ranges present


@pytest.mark.graph
def test_conflicts_pagination():
    p1 = client.get("/api/conflicts", params={"type": "radius", "limit": 5, "offset": 0}).json()
    p2 = client.get("/api/conflicts", params={"type": "radius", "limit": 5, "offset": 5}).json()
    assert p1["total"] == p2["total"] == _conflict_counts()["radius"]
    ids1 = {r["candidate_id"] for r in p1["rows"]}
    ids2 = {r["candidate_id"] for r in p2["rows"]}
    assert ids1.isdisjoint(ids2)  # no overlap across pages


def test_bad_conflict_type_is_422():
    r = client.get("/api/conflicts", params={"type": "banana"})
    assert r.status_code == 422


def test_conflict_types_endpoint():
    r = client.get("/api/conflicts/types")
    assert r.status_code == 200
    types = {t["type"] for t in r.json()["types"]}
    assert types == {"disposition", "radius", "period", "teff"}
