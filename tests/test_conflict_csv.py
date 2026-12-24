"""A conflict list as a CSV file (api/conflict_csv.py): the columns, one cell per source, what a
spreadsheet must not run, and the file's name.

Pure: rows as ``queries.list_conflicts`` gives them, no database. That the file holds the rows that
the page counts is tests/test_conflict_lists.py's business.
"""

import csv
import io

import pytest

from api import conflict_csv

ORIGIN = "https://example.org"
SOURCES = ["exofop_toi", "exofop_ctoi", "nea_toi", "koi", "ps", "pscomppars"]

VERDICTS = {
    "target": "TOI-1836 c", "host": "TOI-1836", "tic_id": "207468071", "resolved": "CONFIRMED",
    "dramatic": True, "dispositions": ["CANDIDATE", "CONFIRMED", "FALSE_POSITIVE"],
    "by_source": [
        {"source": "nea_toi", "disposition": "FALSE_POSITIVE"},
        {"source": "ps", "disposition": "CANDIDATE"},
        {"source": "ps", "disposition": "CONFIRMED"},
        {"source": "pscomppars", "disposition": "CONFIRMED"},
    ],
}
PERIODS = {
    "target": "HD 106315 c", "host": "HD 106315", "tic_id": "56815340", "resolved": "CONFIRMED",
    "resolved_value": 21.05704, "resolved_qualifier": None, "min": 21.05603,
    "max": 1221.27097726164, "spread_pct": 98.3, "times": 58, "unit": "days",
    # the margins that face each other: the upper one of the lower value, and of the higher the only
    # one that there is
    "tension": {"sigma": 405341.9,
                "low": {"value": 21.056614, "err_plus": 5.4e-05, "err_minus": 0.2,
                        "by": "Kokori et al. 2023"},
                "high": {"value": 1221.2709773, "err_plus": 0.0029605, "err_minus": None,
                         "by": "nea_toi"}},
    "by_source": [
        {"source": "ps", "min": 21.05603, "max": 1221.27097726164, "n": 8},
        {"source": "pscomppars", "min": 21.05704, "max": 21.05704, "n": 1},
    ],
}


def _read(attribute, *rows):
    """What a program that reads the file gets: its header, and each row under it."""
    text = conflict_csv.render({"rows": list(rows)}, attribute, ORIGIN)
    table = csv.DictReader(io.StringIO(text, newline=""))
    return table.fieldnames, list(table)


def test_a_verdict_row_has_one_column_per_source():
    header, (row,) = _read("disposition", VERDICTS)
    assert header == ["planet", "host", "tic_id", "address", "resolved_disposition",
                      "false_positive_vs_planet", *SOURCES]
    assert row == {
        "planet": "TOI-1836 c", "host": "TOI-1836", "tic_id": "207468071", "address": "",
        "resolved_disposition": "CONFIRMED", "false_positive_vs_planet": "true",
        "exofop_toi": "", "exofop_ctoi": "", "nea_toi": "FALSE_POSITIVE", "koi": "",
        "ps": "CANDIDATE; CONFIRMED", "pscomppars": "CONFIRMED",
    }


def test_a_number_row_has_the_range_the_spread_and_each_source_s_own_range():
    header, (row,) = _read("period_days", PERIODS)
    assert header == ["planet", "host", "tic_id", "address", "resolved_disposition",
                      "resolved_period_days", "resolved_qualifier", "lowest_period_days",
                      "highest_period_days", "spread_percent", "sigma", "sigma_low",
                      "sigma_low_margin", "sigma_low_by", "sigma_high", "sigma_high_margin",
                      "sigma_high_by", "whole_multiple", *SOURCES]
    assert (row["resolved_period_days"], row["lowest_period_days"], row["highest_period_days"],
            row["spread_percent"], row["whole_multiple"]) == (
        "21.05704", "21.05603", "1221.27097726164", "98.3", "58")
    assert [v for k, v in row.items() if k.startswith("sigma")] == [
        "405341.9", "21.056614", "5.4e-05", "Kokori et al. 2023", "1221.2709773", "0.0029605",
        "nea_toi"]
    assert (row["ps"], row["pscomppars"]) == ("21.05603 to 1221.27097726164", "21.05704")
    assert (row["nea_toi"], row["resolved_qualifier"]) == ("", "")


def test_a_row_whose_values_have_no_margins_leaves_the_sigma_empty():
    _, (row,) = _read("period_days", {**PERIODS, "tension": None})
    assert {v for k, v in row.items() if k.startswith("sigma")} == {""}


def test_a_value_that_is_a_limit_says_so():
    """TOI-3807 b: more than 18.5 Earth radii, beside a range that ends at 10.1."""
    _, (row,) = _read("planet_radius_re", {
        **PERIODS, "resolved_value": 18.49481816, "resolved_qualifier": "lower_limit",
        "min": 8.52, "max": 10.0928, "times": None})
    assert (row["resolved_planet_radius_re"], row["resolved_qualifier"]) == (
        "18.49481816", "lower_limit")


def test_only_periods_have_whole_multiples():
    header, (row,) = _read("teff_k", {**PERIODS, "times": None, "resolved_value": 2566.0,
                                      "min": 2520.0, "max": 2566.0, "by_source": [
                                          {"source": "ps", "min": 2520.0, "max": 2566.0, "n": 9}]})
    assert "whole_multiple" not in header
    # a whole number of kelvins is written as one
    assert (row["resolved_teff_k"], row["lowest_teff_k"], row["ps"]) == (
        "2566", "2520", "2520 to 2566")


def test_an_empty_list_is_a_header_and_nothing_else():
    header, rows = _read("planet_radius_re")
    assert header[:6] == ["planet", "host", "tic_id", "address", "resolved_disposition",
                          "resolved_planet_radius_re"]
    assert header[-6:] == SOURCES and rows == []


def test_a_source_the_graph_gains_later_gets_a_column_of_its_own():
    later = {**PERIODS, "by_source": [{"source": "tess_spoc", "min": 1.5, "max": 1.5, "n": 1}]}
    header, rows = _read("period_days", PERIODS, later)
    assert header[-7:] == [*SOURCES, "tess_spoc"]
    assert [r["tess_spoc"] for r in rows] == ["", "1.5"]


def test_a_row_gives_the_planet_s_address_when_the_api_has_one():
    _, rows = _read(
        "period_days",
        {**PERIODS, "preferred_id": "HD 106315 c"},
        {**PERIODS, "preferred_id": "TOI/7 b'"},  # nothing in a name may leave its place in the URL
        {**PERIODS, "preferred_id": None},
        PERIODS,
    )
    assert [r["address"] for r in rows] == [
        f"{ORIGIN}/target/HD%20106315%20c", f"{ORIGIN}/target/TOI%2F7%20b'", "", ""]


@pytest.mark.parametrize("text", [
    "=HYPERLINK(\"http://example.org\")", "+1+1", "-2+3", "@SUM(A1)", "\t=1+1", "\r=1+1", "\n=1",
    "-", "+-3", "=", "-0x10", "--5",
])
def test_no_cell_begins_a_formula(text):
    """A name comes from other people's tables, and a spreadsheet runs what begins like this."""
    _, (row,) = _read("period_days", {**PERIODS, "target": text})
    assert row["planet"] == f"'{text}"


@pytest.mark.parametrize("text", [
    "-40", "+1.5", "-1.5e-05", "CD-60 6409 b", "2MASS J0249-0557 c", "1RXS 1609 b", "bet Pic b"])
def test_plain_numbers_and_names_stay_as_they_are(text):
    _, (row,) = _read("period_days", {**PERIODS, "target": text})
    assert row["planet"] == text


@pytest.mark.parametrize(("value", "written"), [
    (None, ""), (True, "true"), (False, "false"), (0, "0"), (58, "58"), (2566.0, "2566"),
    (0.45, "0.45"), (1221.27097726164, "1221.27097726164"), (-40.0, "-40"), (4.5e-07, "4.5e-07"),
    (1e22, "1e+22"), ("", ""),
])
def test_cells(value, written):
    assert conflict_csv.cell(value) == written


def test_a_name_with_a_comma_or_a_quote_stays_in_its_cell():
    _, (row,) = _read("period_days", {**PERIODS, "target": 'A, "B" b', "host": "A\nB"})
    assert (row["planet"], row["host"], row["tic_id"]) == ('A, "B" b', "A\nB", "56815340")


@pytest.mark.parametrize(("args", "name"), [
    (("period", "2026-12-22"),
     "exodossier-period-conflicts-2026-12-22-nasa-exoplanet-archive-and-exofop.csv"),
    (("disposition", "2026-12-22", "TOI-1836 c", True),
     "exodossier-disposition-conflicts-false-positive-vs-planet-toi-1836-c-2026-12-22-"
     "nasa-exoplanet-archive-and-exofop.csv"),
    # what was typed cannot write a header of its own, or a path
    (("radius", "2026-12-22", '..\\/"; filename="x.exe\r\nSet-Cookie: a=b'),
     "exodossier-radius-conflicts-filename-x-exe-set-cookie-a-b-2026-12-22-"
     "nasa-exoplanet-archive-and-exofop.csv"),
    (("radius", "2026-12-22", "%_ é"),
     "exodossier-radius-conflicts-2026-12-22-nasa-exoplanet-archive-and-exofop.csv"),
    (("radius", "2026-12-22", "Kepler 11", False, 3.0),
     "exodossier-radius-conflicts-from-3-sigma-kepler-11-2026-12-22-"
     "nasa-exoplanet-archive-and-exofop.csv"),
    (("radius", "2026-12-22", "", False, 2.5),
     "exodossier-radius-conflicts-from-2-5-sigma-2026-12-22-"
     "nasa-exoplanet-archive-and-exofop.csv"),
    (("teff", "", "a" * 100),  # an empty graph has no day
     f"exodossier-teff-conflicts-{'a' * 40}-nasa-exoplanet-archive-and-exofop.csv"),
])
def test_the_file_s_name_says_which_list_which_day_and_whose_data(args, name):
    assert conflict_csv.filename(*args) == name
