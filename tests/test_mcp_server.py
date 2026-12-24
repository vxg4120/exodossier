"""MCP server tests — spawn ``mcp/server.py`` over stdio and exercise every tool.

Confirms the server starts, advertises its nine read-only tools, and that each returns clean,
correctly-shaped JSON — including the same known-data spot checks the HTTP API is held to (a
host whose temperature the catalogs dispute; the dramatic disposition corpus) and the argument
validation the server does itself. Read-only; requires a reachable ``exo`` database and the ``mcp``
SDK (skipped otherwise).
"""

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

anyio = pytest.importorskip("anyio")
pytest.importorskip("mcp")

from mcp.client.stdio import stdio_client  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from api import queries  # noqa: E402
from common.db import get_conn  # noqa: E402
from mcp import ClientSession, StdioServerParameters  # noqa: E402

_SERVER = Path(__file__).resolve().parent.parent / "mcp" / "server.py"
# The SDK starts a server with a handful of variables only. Without DATABASE_URL among them the
# server asks its default database, whichever one these tests were told to use.
_SPAWN = StdioServerParameters(command=sys.executable, args=[str(_SERVER)], env=dict(os.environ))

# The server opens the database on every call, so the module is db-marked; the spot checks on
# the populated catalog carry the graph mark individually, so the tool listing and the error
# paths (not found, bad type, bad limit) still run against an empty, migrated graph.
pytestmark = pytest.mark.db


async def _call(tool: str, args: dict) -> dict:
    """Spawn the server, call one tool, return its parsed JSON payload."""
    async with stdio_client(_SPAWN) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, args)
            assert result.content, f"{tool} returned no content"
            return json.loads(result.content[0].text)


async def _list_tools() -> dict[str, str]:
    """Every tool's name and description, as an agent reads them."""
    async with stdio_client(_SPAWN) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listing = await session.list_tools()
            return {t.name: t.description for t in listing.tools}


def test_server_advertises_all_tools():
    tools = anyio.run(_list_tools)
    assert set(tools) == {
        "catalog_stats", "search_targets", "resolve_target",
        "target_conflicts", "list_conflicts", "new_papers",
        "roman_coverage", "roman_targets", "roman_exposures",
    }


def test_a_tool_that_mentions_the_number_of_a_row_names_the_id_that_lasts():
    """The description is all an agent knows of a tool, and the rebuild reassigns the number."""
    for tool, description in anyio.run(_list_tools).items():
        assert "candidate_id" not in description or "preferred_id" in description, tool


def test_a_tool_reads_one_graph_from_start_to_end():
    """A rebuild that commits while a tool is answering must not put two graphs in one answer."""
    spec = importlib.util.spec_from_file_location("exodossier_mcp_server", _SERVER)
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    with server._ro_db() as db:
        level = db.execute("SHOW transaction_isolation").fetchone()["transaction_isolation"]
        jit = db.execute("SHOW jit").fetchone()["jit"]
    assert level == "repeatable read"
    assert jit == "off"  # as for the API: tests/test_finding_planets.py


@pytest.mark.graph
def test_catalog_stats_tool():
    """The agent's totals are the ones the site shows."""
    data = anyio.run(_call, "catalog_stats", {})
    with get_conn(row_factory=dict_row) as conn:
        site = queries.catalog_stats(conn)
    assert data["stars"] == site["stars"] > 0
    assert data["conflicts"] == site["conflicts"]
    assert 0 < data["conflicts"]["disposition_dramatic"] <= data["conflicts"]["disposition"]


@pytest.mark.graph
def test_search_targets_tool():
    data = anyio.run(_call, "search_targets", {"query": "TRAPPIST-1"})
    assert data["count"] == 7
    assert all(r["host"] == "TRAPPIST-1" for r in data["results"])


@pytest.mark.graph
def test_resolve_target_tool_who_says_what():
    data = anyio.run(_call, "resolve_target", {"id": "Kepler-1517 b"})
    assert data["candidate"]["name"] == "Kepler-1517 b"
    assert data["star"]["name"] == "Kepler-1517"
    assert "disposition" in data["conflict_attributes"]
    assert any(a["attribute"] == "disposition" for a in data["attributes"])


@pytest.mark.parametrize("tool", ["resolve_target", "target_conflicts", "roman_exposures"])
def test_an_id_can_be_given_as_a_number(tool):
    """search_targets answers with a candidate_id that is a number, and the tools refused it."""
    assert anyio.run(_call, tool, {"id": 2_000_000_001})["error"] == "not_found"


@pytest.mark.graph
def test_what_one_tool_finds_the_others_take():
    found = anyio.run(_call, "search_targets", {"query": "TIC 278892590"})["results"][0]
    assert found["preferred_id"] == "TRAPPIST-1 b"
    for id in (found["preferred_id"], found["candidate_id"], str(found["candidate_id"]),
               "TIC 278892590", "TRAPPIST-1b"):
        for tool in ("resolve_target", "target_conflicts"):
            who = anyio.run(_call, tool, {"id": id})
            planet = who["candidate"] if tool == "resolve_target" else who
            assert planet["preferred_id"] == "TRAPPIST-1 b", (tool, id)


@pytest.mark.graph
def test_target_conflicts_tool_teff():
    """TRAPPIST-1 was the example here, for the 5,780 K that the TESS lists give an unmeasured
    star. That is no longer a conflict, so the example is whichever host has the widest one."""
    first = anyio.run(_call, "list_conflicts", {"type": "teff", "limit": 1})["rows"][0]
    data = anyio.run(_call, "target_conflicts", {"id": str(first["candidate_id"])})
    assert data["has_conflict"] is True
    assert "teff_k" in data["conflict_attributes"]
    teff = next(c for c in data["conflicts"] if c["attribute"] == "teff_k")
    values = {float(a["value"]) for a in teff["assertions"] if a["set_aside"] is None}
    assert (min(values), max(values)) == (first["min"], first["max"])
    trappist = anyio.run(_call, "target_conflicts", {"id": "TRAPPIST-1 b"})
    assert "teff_k" not in trappist["conflict_attributes"]


def test_target_conflicts_tool_not_found():
    data = anyio.run(_call, "target_conflicts", {"id": "definitely-not-a-target-zzz"})
    assert data.get("error") == "not_found"


@pytest.mark.graph
def test_list_conflicts_tool_disposition_dramatic():
    """The dramatic cases lead the list, and each really is a planet to one source and a false
    positive to another."""
    data = anyio.run(_call, "list_conflicts", {"type": "disposition", "limit": 3})
    assert data["total"] >= len(data["rows"]) > 0
    first = data["rows"][0]
    assert first["dramatic"] is True
    who = anyio.run(_call, "target_conflicts", {"id": str(first["candidate_id"])})
    said = next(c for c in who["conflicts"] if c["attribute"] == "disposition")
    words = {a["canonical_disposition"] for a in said["assertions"]}
    assert "FALSE_POSITIVE" in words and words & {"CONFIRMED", "KNOWN_PLANET"}


@pytest.mark.graph
def test_list_conflicts_tool_finds_one_planet():
    args = {"type": "disposition", "q": "kepler 1517", "dramatic": True}
    data = anyio.run(_call, "list_conflicts", args)
    assert [r["target"] for r in data["rows"]] == ["Kepler-1517 b"]
    assert data["total"] == 1 < data["unfiltered_total"]


def test_list_conflicts_tool_bad_type():
    data = anyio.run(_call, "list_conflicts", {"type": "banana"})
    assert data.get("error") == "bad_type"


@pytest.mark.parametrize(("args", "named"), [
    ({"type": "radius", "dramatic": True}, "dramatic="),
    ({"type": "disposition", "min_sigma": 3}, "min_sigma="),
    ({"type": "radius", "min_sigma": -1}, "min_sigma="),
    ({"type": "radius", "min_sigma": 1001}, "min_sigma="),
])
def test_list_conflicts_tool_refuses_a_filter_the_list_does_not_have(args, named):
    """An answer without the filter would pass for one with it."""
    data = anyio.run(_call, "list_conflicts", args)
    assert data.get("error") == "bad_argument"
    assert data["message"].startswith(named)


@pytest.mark.graph
def test_list_conflicts_tool_keeps_what_the_margins_do_not_explain():
    data = anyio.run(_call, "list_conflicts", {"type": "radius", "min_sigma": 3, "limit": 200})
    assert 0 < data["total"] < data["unfiltered_total"]
    assert all(r["tension"]["sigma"] >= 3 for r in data["rows"])


@pytest.mark.parametrize(
    ("tool", "args", "name"),
    [
        ("search_targets", {"query": "TRAPPIST-1", "limit": 0}, "limit"),
        ("search_targets", {"query": "TRAPPIST-1", "limit": 201}, "limit"),
        ("list_conflicts", {"type": "disposition", "limit": 0}, "limit"),
        ("list_conflicts", {"type": "disposition", "offset": -1}, "offset"),
        ("list_conflicts", {"type": "disposition", "offset": 1_000_001}, "offset"),
        ("new_papers", {"kind": "first", "limit": 0}, "limit"),
        ("new_papers", {"offset": -1}, "offset"),
        ("roman_targets", {"limit": 201}, "limit"),
        ("roman_exposures", {"id": "Kepler-1413 b", "offset": -1}, "offset"),
    ],
)
def test_out_of_range_limit_and_offset_are_refused_before_sql(tool, args, name):
    """A limit outside 1..200 or an offset outside 0..1,000,000 comes back as a bad_argument
    payload that names the argument, never as a database error or an unbounded query."""
    data = anyio.run(_call, tool, args)
    assert data.get("error") == "bad_argument"
    assert data["message"].startswith(f"{name}=")


@pytest.mark.parametrize("kind", ["changed", "first", "new"])
def test_the_tool_of_the_new_papers_answers_on_any_migrated_database(kind):
    page = anyio.run(_call, "new_papers", {"kind": kind, "limit": 2, "offset": 1})
    assert set(page) == {"kind", "as_of", "since", "rows", "total", "limit", "offset"}
    assert (page["kind"], page["limit"], page["offset"]) == (kind, 2, 1)
    assert len(page["rows"]) == min(2, max(0, page["total"] - 1))
    if page["as_of"] is None:
        assert page["since"] is None and page["total"] == 0
    for row in page["rows"]:
        assert page["since"] <= row["released"] <= page["as_of"]
        assert row["preferred_id"] and row["paper"]
        assert ("before" in row, "numbers" in row) == (kind == "changed", kind == "new")


def test_the_tool_of_the_new_papers_names_its_kinds():
    refused = anyio.run(_call, "new_papers", {"kind": "newest"})
    assert (refused["error"], refused["valid_kinds"]) == ("bad_kind", ["changed", "first", "new"])


def test_the_roman_tools_answer_on_any_migrated_database():
    covered = anyio.run(_call, "roman_coverage", {})
    assert covered["launched"] == "2026-08-30"
    assert covered["coverage"]["stars_imaged"] <= covered["coverage"]["stars"]
    page = anyio.run(_call, "roman_targets", {"kind": "all", "limit": 2})
    assert page["kind"] == "all" and len(page["rows"]) <= 2 <= max(2, page["total"])
    # each listed host's files are the exposures it was credited with
    for row in page["rows"]:
        files = anyio.run(_call, "roman_exposures",
                          {"id": str(row["candidates"][0]["candidate_id"]), "limit": 1})
        assert files["total"] == row["n_exposures"]


def test_the_roman_tools_refuse_what_they_cannot_answer():
    assert anyio.run(_call, "roman_targets", {"kind": "moons"})["error"] == "bad_kind"
    assert anyio.run(_call, "roman_exposures", {"id": "no-such-planet-zzz"})["error"] == "not_found"
