"""Wave 1 identity pipeline CLI: build the graph, extract assertions, resolve winners, mark the
stars Roman has imaged, summarize.

Every phase is idempotent (the build drops the derived graph and makes it again from the raw
landing tables), so the whole thing is safe to re-run. One transaction: commit only if all phases
succeed. The API serves the previous graph until then.
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common.db import get_autocommit_conn, get_conn
from identity import assertions, build, resolve, roman


def run_pipeline(conn) -> dict:
    """build -> assertions -> resolve -> Roman coverage, without committing. Returns a merged
    summary dict."""
    roman.set_aside(conn)
    build_stats = build.build(conn)
    assertions.extract(conn)
    resolve_stats = resolve.resolve(conn)
    try:
        with conn.transaction():  # a savepoint: the graph above stands whatever happens in here
            coverage = roman.cover(conn)
    except Exception as exc:  # noqa: BLE001 - a telescope's images must not hold the catalogs back
        coverage = {"roman_stars": f"{roman.put_back(conn)} kept from the last rebuild"}
        # the nightly sends the owner every line that starts with "!!"
        print(f"!! exo Roman coverage failed, so the last one is still shown: {exc!r}")
    return summarize(conn, build_stats, {**resolve_stats, **coverage})


def summarize(conn, build_stats, resolve_stats) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM star")
        stars = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM candidate")
        candidates = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM entity_identifier")
        crosswalk = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM source_assertion")
        asserts = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM merge_log")
        merges = cur.fetchone()[0]
        cur.execute("SELECT rule_fired, count(*) FROM merge_log GROUP BY rule_fired ORDER BY 1")
        by_rule = dict(cur.fetchall())
    return {
        "stars": stars, "candidates": candidates, "crosswalk_rows": crosswalk,
        "source_assertions": asserts, "merge_log_rows": merges, "merge_log_by_rule": by_rule,
        **build_stats, **resolve_stats,
    }


def vacuum() -> None:
    """Free the space that the previous graph's rows still take, so that the next rebuild writes
    there and the tables stop growing. After the commit, on a connection of its own: VACUUM cannot
    run inside a transaction."""
    conn = get_autocommit_conn()
    try:
        conn.execute(f"VACUUM (ANALYZE) {build._DERIVED_TABLES}")
    finally:
        conn.close()


def main() -> None:
    conn = get_conn()
    try:
        summary = run_pipeline(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print("=== identity build summary ===")
    for key, value in summary.items():
        print(f"{key}: {value}")
    vacuum()


if __name__ == "__main__":
    main()
