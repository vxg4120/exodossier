"""Generates docs/reports/conflict_report.md — the "nobody agrees on a planet" artifact (SPEC
Wave 1 §6).

Pure SQL against the identity graph + string formatting (no plotting deps). It reads only the
tables the identity engine populated; it never invokes the engine. "Disagreements are data, not
errors": every number is a live query, every example is a real, citable object. What counts as a
disagreement, and which rows are one planet, comes from api/queries.py, so the report and the site
give the same counts.

Two entry points:
  - generate_report(conn) -> str: pure, returns markdown; tests call it against their own
    (uncommitted) transaction so seeded fixtures are visible without a commit.
  - main(): the `make report` entry point — opens a connection, writes the file.

Determinism: every query has an explicit ORDER BY so the committed report is byte-stable except
for the generated-at timestamp.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from psycopg.rows import dict_row

from api import queries
from common.db import get_conn

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_REPORT_PATH = REPO_ROOT / "docs" / "reports" / "conflict_report.md"

EXAMPLE_LIMIT = 12


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def _md_table(cols, rows) -> str:
    if not rows:
        return "_(none)_\n"
    out = ["| " + " | ".join(cols) + " |", "| " + " | ".join(["---"] * len(cols)) + " |"]
    for row in rows:
        out.append("| " + " | ".join(_fmt(v) for v in row) + " |")
    return "\n".join(out) + "\n"


_NAMED = """
    SELECT x.*, x.eid AS candidate_id, c.canonical_name AS name, c.disposition,
           s.canonical_name AS host, s.tic_id
    FROM conflicted x
    JOIN candidate c ON c.candidate_id = x.eid
    JOIN star s ON s.star_id = c.star_id
"""


def _range(claims: dict) -> str:
    """"koi: 2" for one value, "ps: 2–4 (3)" for a range and the number of claims in it."""
    lo, hi = claims["min"], claims["max"]
    return (f"{claims['source']}: {lo:.4g}" if lo == hi
            else f"{claims['source']}: {lo:.4g}–{hi:.4g} ({claims['n']})")


def _numeric_conflicts(cur, attribute: str) -> list[dict]:
    """The planets (or hosts, each under its first planet) whose sources disagree on
    ``attribute``, widest spread first; the ones the report prints say what each source has."""
    spec = queries.ATTRIBUTES[attribute]
    level = "candidate_id" if spec["level"] == "candidate" else "star_id"
    rows = cur.execute(
        queries._numeric_conflict_cte(level) + _NAMED
        + "ORDER BY x.spread DESC, c.canonical_name, c.candidate_id",
        {"attr": attribute, "numre": queries.NUM_RE, "threshold": spec["threshold"]},
    ).fetchall()
    shown = rows[:EXAMPLE_LIMIT]
    by_source = queries._numeric_by_source(cur.connection, attribute, shown, spec["level"])
    for r in shown:
        r["detail"] = "; ".join(_range(claims) for claims in by_source[r["candidate_id"]])
    return rows


# --- disposition fights -------------------------------------------------------


def _disposition_fights(cur) -> list[dict]:
    """The planets the catalogs judge differently, those with a FALSE_POSITIVE against a
    CONFIRMED or KNOWN_PLANET first."""
    rows = cur.execute(
        queries._DISPO_CTE + _NAMED
        + "ORDER BY x.dramatic DESC, cardinality(x.dispositions) DESC, c.canonical_name, "
          "c.candidate_id"
    ).fetchall()
    shown = rows[:EXAMPLE_LIMIT]
    by_source = queries._dispo_by_source(cur.connection, [r["candidate_id"] for r in shown])
    for r in shown:
        r["detail"] = "; ".join(f"{claim['source']}={claim['disposition']}"
                                for claim in by_source[r["candidate_id"]])
    return rows


# --- crosswalk stats ----------------------------------------------------------


def _tuples(cur) -> list[tuple]:
    return [tuple(row.values()) for row in cur.fetchall()]


def _crosswalk_stats(cur):
    cur.execute(
        "SELECT id_type, count(*) FROM entity_identifier GROUP BY id_type ORDER BY id_type"
    )
    by_id_type = _tuples(cur)
    cur.execute(
        """
        SELECT n_types, count(*) AS stars
        FROM (
            SELECT star_id, count(DISTINCT id_type) AS n_types
            FROM entity_identifier WHERE star_id IS NOT NULL GROUP BY star_id
        ) t
        GROUP BY n_types ORDER BY n_types
        """
    )
    id_type_hist = _tuples(cur)
    cur.execute(
        "SELECT rule_fired, count(*) FROM merge_log GROUP BY rule_fired ORDER BY rule_fired"
    )
    by_rule = _tuples(cur)
    return by_id_type, id_type_hist, by_rule


def _ingest_ledger(cur):
    cur.execute(
        """
        SELECT source, endpoint, status, rows_ingested, bytes_downloaded, finished_at
        FROM (
            SELECT DISTINCT ON (source, endpoint) source, endpoint, status, rows_ingested,
                   bytes_downloaded, finished_at
            FROM ingest_run
            ORDER BY source, endpoint, finished_at DESC NULLS LAST
        ) last_per_endpoint
        ORDER BY source, endpoint
        """
    )
    return [d.name for d in cur.description], _tuples(cur)


def _counts(cur) -> dict:
    out = {}
    for label, sql in (
        ("stars", "SELECT count(*) FROM star"),
        ("candidates", "SELECT count(*) FROM candidate"),
        ("crosswalk", "SELECT count(*) FROM entity_identifier"),
        ("assertions", "SELECT count(*) FROM source_assertion"),
        ("merges", "SELECT count(*) FROM merge_log"),
    ):
        out[label] = cur.execute(sql).fetchone()["count"]
    return out


# --- assembly -----------------------------------------------------------------


def generate_report(conn) -> str:
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    out: list[str] = []
    rows_as, conn.row_factory = conn.row_factory, dict_row  # what api.queries reads
    try:
        with conn.cursor() as cur:
            counts = _counts(cur)
            ledger_cols, ledger_rows = _ingest_ledger(cur)
            period_conf = _numeric_conflicts(cur, "period_days")
            radius_conf = _numeric_conflicts(cur, "planet_radius_re")
            teff_conf = _numeric_conflicts(cur, "teff_k")
            rstar_conf = _numeric_conflicts(cur, "rstar_rsun")
            all_fights = _disposition_fights(cur)
            by_id_type, id_type_hist, by_rule = _crosswalk_stats(cur)
    finally:
        conn.row_factory = rows_as
    fp_vs_conf = [f for f in all_fights if f["dramatic"]]

    def tic(row):
        return f"TIC {row['tic_id']}" if row["tic_id"] else "(no TIC)"

    def planets(conflicts):
        return [(c["name"], c["host"], c["disposition"] or "", f"{c['spread'] * 100:.0f}%",
                 c["detail"]) for c in conflicts[:EXAMPLE_LIMIT]]

    out.append("# ExoDossier Conflict Report v0\n")
    out.append(f"\nGenerated at: {now}\n")
    out.append(
        "\nNobody agrees on a planet. Every row below is a live query against the identity graph: "
        "the same star or candidate, described differently by TOI vs CTOI vs the NASA Archive's "
        "per-publication `ps` rows vs the `pscomppars` composite vs the Kepler KOI table. "
        "Disagreements are data, not errors.\n"
    )

    out.append("\n## Graph at a glance\n\n")
    out.append(
        f"- Stars: **{counts['stars']:,}**  |  Candidates: **{counts['candidates']:,}**\n"
        f"- Crosswalk identifiers: **{counts['crosswalk']:,}**  |  "
        f"Source assertions: **{counts['assertions']:,}**  |  "
        f"merge_log rows: **{counts['merges']:,}**\n"
    )

    out.append("\n## Ingestion ledger (last run per endpoint)\n\n")
    out.append(_md_table(ledger_cols, ledger_rows))

    # 1. Disposition fights (the headline).
    out.append("\n## 1. Disposition fights: is it even a planet?\n\n")
    out.append(
        f"Candidates that the catalogs judge differently (a planet, controversial, ambiguous, a "
        f"candidate or a false positive): **{len(all_fights):,}**. Of those, "
        f"**{len(fp_vs_conf):,}** are the dramatic kind — one "
        "catalog calls it a FALSE POSITIVE while another calls it CONFIRMED or a KNOWN PLANET.\n\n"
    )
    columns = ["candidate", "host", "who says what"]
    rows = [(f["name"], f["host"], f["detail"]) for f in all_fights[:EXAMPLE_LIMIT]]
    out.append("**FALSE POSITIVE vs CONFIRMED/KNOWN — named examples:**\n\n")
    out.append(_md_table(columns, rows[:len(fp_vs_conf)]))
    if len(fp_vs_conf) < 3:
        out.append("\n**All disposition disagreements — named examples:**\n\n")
        out.append(_md_table(columns, rows))

    # 2. Radius conflicts.
    out.append("\n## 2. Same candidate, conflicting planet radius (> 10% across sources)\n\n")
    out.append(
        f"Count: **{len(radius_conf):,}** candidates. The widest are failed fits in automatic "
        "catalogs. In about half of all of them the gap is the star's: a transit measures the "
        "planet against its star, and the sources give the star different sizes. A gap that "
        "crosses 1.6 Earth radii decides between a rocky planet and a small Neptune.\n\n"
    )
    out.append(_md_table(["candidate", "host", "disposition", "spread", "R_Earth by source"],
                         planets(radius_conf)))

    # 3. Period conflicts.
    out.append("\n## 3. Same candidate, conflicting orbital period (> 1% across sources)\n\n")
    out.append(
        f"Count: **{len(period_conf):,}** candidates. The widest are mostly whole multiples of "
        "the true period: the TESS list gives the time between the two transits it saw.\n\n"
    )
    out.append(_md_table(["candidate", "host", "disposition", "spread", "period_days by source"],
                         planets(period_conf)))

    # 4. Stellar-parameter conflicts (HZ-moving).
    out.append("\n## 4. Host stellar-parameter conflicts (would move HZ membership)\n\n")
    out.append(
        f"Hosts whose effective temperature disagrees by > 5% across sources: "
        f"**{len(teff_conf):,}** — Kane 2014: a ~5% Teff error shifts the habitable-zone boundary "
        "by ~10%, so these are stars whose HZ membership depends on which catalog you trust. "
        f"Stellar-radius disagreements > 10%: **{len(rstar_conf):,}**.\n\n"
    )
    rows = [(c["host"], tic(c), f"{c['mx'] - c['mn']:.0f} K", f"{c['spread'] * 100:.0f}%",
             c["detail"]) for c in teff_conf[:EXAMPLE_LIMIT]]
    out.append("**Biggest Teff disagreements:**\n\n")
    out.append(_md_table(["host", "tic", "delta", "spread", "Teff (K) by source"], rows))
    rows = [(c["host"], tic(c), f"{c['spread'] * 100:.0f}%", c["detail"])
            for c in rstar_conf[:EXAMPLE_LIMIT]]
    out.append("\n**Biggest stellar-radius disagreements:**\n\n")
    out.append(_md_table(["host", "tic", "spread", "R_sun by source"], rows))

    # 5. Crosswalk stats.
    out.append("\n## 5. Crosswalk statistics\n\n")
    out.append("**Identifiers by type:**\n\n")
    out.append(_md_table(["id_type", "count"], by_id_type))
    out.append("\n**Distinct identifier-types per star (breadth of the graph):**\n\n")
    out.append(_md_table(["distinct_id_types", "stars"], id_type_hist))
    out.append("\n**merge_log by rule (every link + flagged non-merge is audited):**\n\n")
    out.append(_md_table(["rule_fired", "count"], by_rule))

    return "".join(out)


def write_report(conn, path: pathlib.Path = DEFAULT_REPORT_PATH) -> pathlib.Path:
    content = generate_report(conn)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def main() -> None:
    conn = get_conn()
    try:
        path = write_report(conn)
        print(f"wrote {path}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
