"""Rows of the NASA Exoplanet Archive's planet tables for tests, landed the way the loader does it:
as a CSV with exactly the columns the loader's own query asks for."""

import csv
import io

from ingest import loaders

COLMAPS = {"ps": loaders._PS_COLS, "pscomppars": loaders._PSCOMPPARS_COLS}

# what the composite writes in a *_reflink column for a value nobody published
CALCULATED = ("<a refstr=CALCULATED_VALUE href=/docs/pscp_calc.html target=_blank>"
              "Calculated Value</a>")


def paper(ref: str) -> str:
    """A reference as the Archive writes it: ``paper("Doe et al. 2027")``."""
    slug = ref.upper().replace(" ", "_").replace(".", "")
    return f"<a refstr={slug} href=https://ui.adsabs.harvard.edu/abs/x target=ref> {ref} </a>"


def columns(table: str) -> list[str]:
    """The column list of the loader's query for ``table``."""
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
    loaders._land(conn, f"raw_{table}", parsed, COLMAPS[table], run)
    return run
