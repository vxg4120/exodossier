"""What a typed text can mean (api/spellings.py), read without a database. That the graph is asked
for it, in search and behind every address, is tests/test_finding_planets.py."""

import pytest

from api import famous
from api.spellings import FAMOUS, Reading, readings, squash


def _names(typed: str) -> list[str]:
    """The names that ``typed`` is read as, best first, but for the ones of whole systems."""
    return [r.keys[0] for r in readings(typed) if not r.id_type and len(r.keys) == 1]


@pytest.mark.parametrize("typed", ["Kepler-452 b", "TOI 700.01", "700.01", "278892590", "Gaia-4 b",
                                   "Proxima", "GJ 581 c", "K00752.01"])
def test_the_text_as_typed_is_tried_first(typed):
    """So that no rule can take a name that is stored: whatever opened a page still opens it."""
    assert readings(typed)[0] == Reading((squash(typed),), text=typed)


@pytest.mark.parametrize(("typed", "stored"), [
    ("Kepler-452b", "Kepler-452 b"),
    ("kepler 452 B", "Kepler-452 b"),
    ("TRAPPIST1e", "TRAPPIST-1 e"),
    ("HD209458", "HD 209458"),
    ("HAT\u2011P\u201111 b", "HAT-P-11 b"),  # the hyphens that a web page puts in
    ("Kepler\u2013452\u00a0b", "Kepler-452 b"),
    ("51 Pegasi b", "51 Peg b"),
    ("55 Cancri", "55 Cnc"),
    ("Dimidium", "51 Peg b"),
    ("Proxima b", "Proxima Cen b"),
    ("Proxima Centauri", "Proxima Cen"),
    ("Barnard's Star b", "Barnard b"),
    ("Barnard\u2019s star c", "Barnard c"),
    ("Barnards Star b", "Barnard b"),
    ("kapteyns star", "Kapteyn"),
    ("Teegardens Star d", "Teegarden's Star d"),
    ("Beta Pictoris b", "bet Pic b"),
    ("\u03b2 Pic b", "bet Pic b"),
    ("Upsilon Andromedae d", "ups And d"),
    ("Gamma\u00b9 Leonis b", "gam1 Leo b"),
    ("16 Cygni B b", "16 Cyg B b"),
    ("47 Ursae Majoris b", "47 UMa b"),
    ("Bo\u00f6tis 1", "Bootis 1"),
    ("\u00c6gir", "AEgir"),
    ("Kua\u02bbkua", "Kua'kua"),
    ("Kua`kua", "Kua'kua"),
    ("Gliese 581 c", "GJ 581 c"),
    ("Gl 581 c", "GJ 581 c"),
    ("GJ 86 b", "Gl 86 b"),
    ("PSR B1257 12 c", "PSR B1257+12 c"),  # a blank for the plus sign
    ("PSR 1257+12 c", "PSR B1257+12 c"),
    ("PSR 1257 12", "PSR B1257+12"),
    ("bd 20 2457", "BD+20 2457"),
    ("BD 05 4868 A b", "BD+05 4868 A b"),
    ("2MASS J03590986 2009361", "2MASS J03590986+2009361"),
    ("WD 1856 b", "WD 1856+534 b"),
    ("WD1856", "WD 1856+534"),
])
def test_a_name_is_read_the_way_the_catalogs_write_it(typed, stored):
    assert squash(stored) in _names(typed)


def test_every_spelling_of_a_famous_planet_leads_to_it():
    assert famous.FAMOUS is FAMOUS  # one list for the page, the search and the addresses
    for name, aliases in FAMOUS:
        for alias in aliases:
            assert squash(name) in _names(alias), alias


@pytest.mark.parametrize(("typed", "kind", "number"), [
    ("TOI-700.01", "toi", "700.01"),
    ("toi 700.01", "toi", "700.01"),
    ("TOI0700.01", "toi", "700.01"),
    ("CTOI 275570329.01", "ctoi", "275570329.01"),
    ("KOI-752.01", "koi", "k00752.01"),
    ("KOI K00752.01", "koi", "k00752.01"),
    ("TIC 278892590", "tic", "278892590"),
    ("TIC278892590", "tic", "278892590"),
    ("tic-278892590", "tic", "278892590"),
    ("KIC 8311864", "kic", "8311864"),
    ("EPIC 201912552", "epic", "201912552"),
    ("Gaia DR3 2635476908753563008", "gaia_dr3", "gaiadr32635476908753563008"),
])
def test_a_number_is_looked_up_in_its_own_catalog_only(typed, kind, number):
    assert [r for r in readings(typed) if r.id_type] == [Reading((number,), id_type=kind)]
    # the bare number would be another catalog's too, and the number of a row
    assert number.removeprefix("gaiadr3") not in _names(typed)


@pytest.mark.parametrize("typed", ["4351", "700.01", "K2-18 b", "Gaia-4 b", "KOI", "TOI-700 d"])
def test_what_does_not_name_its_catalog_is_no_catalog_number(typed):
    assert not [r for r in readings(typed) if r.id_type]


def test_a_whole_system_is_found_through_its_planets_and_last():
    """"TOI 700" is the star TOI-700. Only where no star has the name does the number, or the name
    that only the planets carry, open the first of them that there is."""
    star, *_, numbers, letters = readings("TOI 700")
    assert star == Reading(("toi700",), text="TOI 700")
    assert (numbers.id_type, numbers.keys[:2], numbers.keys[-1]) == (
        "toi", ("700.01", "700.02"), "700.99")
    assert letters.keys[:2] == ("toi700b", "toi700c")
    assert readings("Kepler-90")[-1].keys[-1] == "kepler90z"
    assert readings("KOI-752")[-2].keys[0] == "k00752.01"
    assert readings("55 Cancri")[-2].keys[3] == "55cnce"


@pytest.mark.parametrize("typed", ["", "   ", "-", " - ", "\0", "TOI-700\0"])
def test_a_text_that_can_name_nothing_has_no_reading(typed):
    """Postgres refuses a text with a NUL character, so it is never asked."""
    assert readings(typed) == []
