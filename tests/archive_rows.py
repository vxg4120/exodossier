"""Rows of the catalogs for tests, landed the way the loader does it: as a CSV with exactly the
columns the loader's own query asks for (the Archive's tables), or that the loader and the claims
read (the two ExoFOP lists)."""

import csv
import io
import re

from identity import assertions
from ingest import loaders

COLMAPS = {"ps": loaders._PS_COLS, "pscomppars": loaders._PSCOMPPARS_COLS,
           "toi": loaders._NEA_TOI_COLS, "cumulative": loaders._KOI_COLS,
           "exofop_toi": loaders._EXOFOP_TOI_COLS, "exofop_ctoi": loaders._EXOFOP_CTOI_COLS}
_RAW_TABLES = {"toi": "raw_nea_toi", "cumulative": "raw_koi_cumulative"}  # else raw_<table>

# what the composite writes in a *_reflink column for a value nobody published
CALCULATED = ("<a refstr=CALCULATED_VALUE href=/docs/pscp_calc.html target=_blank>"
              "Calculated Value</a>")


def paper(ref: str) -> str:
    """A reference as the Archive writes it: ``paper("Doe et al. 2027")``."""
    slug = ref.upper().replace(" ", "_").replace(".", "")
    return f"<a refstr={slug} href=https://ui.adsabs.harvard.edu/abs/x target=ref> {ref} </a>"


def read_by_the_claims(table: str) -> set[str]:
    """The columns of ``table`` that a claim takes from the raw row as it was landed."""
    source = {"toi": "nea_toi", "cumulative": "koi"}.get(table, table)
    specs = [*assertions._CANDIDATE_ATTRS[source], *assertions._STAR_ATTRS.get(source, [])]
    return set(re.findall(r"extra->>'([^']+)'", str(specs).replace("\\'", "'")))


def columns(table: str) -> list[str]:
    """The column list of the loader's query for ``table``; of an ExoFOP list, the headers that
    are read."""
    if table not in loaders.NEA_QUERIES:
        mapped = [header for _typed, header, _kind in COLMAPS[table]]
        return [*mapped, *sorted(read_by_the_claims(table) - {*mapped})]
    selected = loaders.NEA_QUERIES[table].removeprefix("select ").removeprefix("distinct ")
    return [c.strip() for c in selected.split(" from ")[0].split(",")]


def land(conn, table: str, *rows: dict) -> int:
    """Land ``rows`` (column -> text; an unknown column is an error) as one ok run."""
    text = io.StringIO()
    writer = csv.DictWriter(text, columns(table))
    writer.writeheader()
    writer.writerows(rows)
    run = conn.execute(
        "INSERT INTO ingest_run (source, endpoint, started_at, finished_at, status) "
        "VALUES ('nea', %s, now(), now(), 'ok') RETURNING ingest_run_id", (f"tap_{table}",)
    ).fetchone()[0]
    parsed = loaders.parse_rows(text.getvalue(), COLMAPS[table])
    loaders._land(conn, _RAW_TABLES.get(table, f"raw_{table}"), parsed, COLMAPS[table], run)
    return run
