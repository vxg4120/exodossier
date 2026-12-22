"""The planets and stars that have names of their own: Dimidium is 51 Peg b, and Helvetios its star.

The names come from NASA's archive by hand (scripts/collect_proper_names.py) and go into the graph
as one more identifier. That they are found and shown is tests/test_finding_planets.py and
tests/test_entity_head.py."""

import json
import unicodedata
from collections import Counter

import pytest
from psycopg.rows import dict_row

from api.queries import resolve_target, search_targets
from identity import build
from scripts import collect_proper_names as collect
from tests.archive_rows import land

NAMED = json.loads(build._PROPER_NAMES.read_text(encoding="utf-8"))

# cut from the alias service's answer for HD 224693
AXOLOTL = {"system": {"objects": {
    "stellar_set": {"stars": {"HD 224693": {"alias_set": {
        "default_name": "HD 224693",
        "aliases": ["TIC 114807081", "Ax&oacute;lotl", "HD 224693"]}}}},
    "planet_set": {"planets": {"HD 224693 b": {"alias_set": {
        "default_name": "HD 224693 b",
        "aliases": ["TIC 114807081 b", "X&oacute;lotl", "Ax&oacute;lotl b", "HD 224693 b"]}}}},
}}}


def test_the_words_among_nasas_names_are_the_proper_ones():
    table = ('resolved_name\n"POLTERGEIST"\n"TAPHAO THONG"\n"BARNARDS STAR"\n"LICH b"\n"alf Cen"\n'
             '"AU Mic"\n"HU Aqr AB"\n"FOMALHAUT A"\n"POLTERGEIST"\n')
    assert collect.proper_words(table) == ["BARNARDS STAR", "POLTERGEIST", "TAPHAO THONG"]


def test_an_answer_gives_each_name_to_its_planet_or_star_with_its_accents():
    words = {"AXOLOTL", "XOLOTL"}
    assert collect.names_in(AXOLOTL, words) == {
        "planets": {"HD 224693 b": ["Xólotl"]}, "stars": {"HD 224693": ["Axólotl"]}}
    assert collect.names_in({"manifest": {"lookup_status": "System not found"}}, words) == {
        "planets": {}, "stars": {}}
    # the service writes the apostrophe of Koyopa' as an accent, which nobody can type
    koyopa = json.loads(json.dumps(AXOLOTL).replace("X&oacute;lotl", "Koyopa&#789;"))
    assert collect.names_in(koyopa, {"KOYOPA"})["planets"] == {"HD 224693 b": ["Koyopa'"]}


def test_the_file_holds_names_and_gives_none_away_twice():
    planets, stars = NAMED["planets"], NAMED["stars"]
    assert planets["51 Peg b"] == ["Dimidium"] and stars["51 Peg"] == ["Helvetios"]
    assert planets["PSR B1257+12 c"] == ["Poltergeist"]
    names = [n for named in (planets, stars) for own in named.values() for n in own]
    assert len(names) > 300
    assert not [n for n, times in Counter(map(collect.letters, names)).items() if times > 1]
    assert not [n for n in names if any(c.isdigit() for c in n) or "&" in n or n != n.strip()]
    # a letter and its accent are one character wherever there is one, as people type it
    assert not [n for n in names if unicodedata.normalize("NFC", n) != n or "\u0315" in n]


@pytest.mark.db
def test_the_graph_takes_the_names_as_identifiers_and_joins_nothing_by_them(empty_catalog):
    host = {"hostname": "Test-1", "tic_id": "TIC 990000001", "ra": "10", "dec": "20"}
    land(empty_catalog, "ps", *(
        {**host, "pl_name": f"Test-1 {letter}", "default_flag": "1", "pl_orbper": period}
        for letter, period in (("b", "3"), ("c", "30"))))
    build.build(empty_catalog)
    before = empty_catalog.execute("SELECT count(*) FROM candidate").fetchone()

    stats = build._link_proper_names(empty_catalog, {
        "planets": {"Test-1 c": ["Xólotl"], "Nobody b": ["Nemo"]},
        "stars": {"Test-1": ["Luyten's star"]}})

    assert stats == {"proper_names": 2}
    assert empty_catalog.execute("SELECT count(*) FROM candidate").fetchone() == before
    assert sorted(empty_catalog.execute(
        "SELECT coalesce(c.canonical_name, s.canonical_name), ei.id_type, ei.id_value "
        "FROM entity_identifier ei LEFT JOIN candidate c USING (candidate_id) "
        "LEFT JOIN star s ON s.star_id = ei.star_id "
        "JOIN merge_log m ON m.rule_fired = 'proper_name' AND m.details->>'id_value' = ei.id_value "
    ).fetchall()) == [
        ("Test-1", "proper_name", "Luyten's star"), ("Test-1", "spelling", "Luytens star"),
        ("Test-1 b", "name", "Luyten's star b"), ("Test-1 b", "spelling", "Luytens star b"),
        ("Test-1 c", "name", "Luyten's star c"), ("Test-1 c", "proper_name", "Xólotl"),
        ("Test-1 c", "spelling", "Luytens star c"), ("Test-1 c", "spelling", "Xolotl")]

    # with accents and apostrophes, without them, and with the apostrophe of a phone
    empty_catalog.row_factory = dict_row
    for typed in ("Xólotl", "xolotl", "Luyten's star c", "Luytens Star c", "Luyten\u2019s star c"):
        assert [r["target"] for r in search_targets(empty_catalog, typed)] == ["Test-1 c"], typed
    # what is there for the search alone is no name that the page lists
    listed = resolve_target(empty_catalog, "xolotl")["identifiers"]
    assert {i["id_type"] for i in listed} == {"name", "proper_name", "tic"}
    assert {i["id_value"] for i in listed} == {
        "Test-1", "Test-1 c", "Luyten's star", "Luyten's star c", "Xólotl", "990000001"}
