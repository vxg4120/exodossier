"""Run every catalog pull once, politely (20h runlog.DAILY freshness gate per endpoint): the six
Wave 1 catalogs, then what the Roman telescope has imaged.

Each loader owns its own ledger row; a failure in one source is logged (ingest_run.status =
'error') and does not abort the others (honest failures: ledger the error, keep going). The exit
status is 1 when any of them failed: the nightly on the server reports a step to the owner only when
it exits non-zero, and goes on to rebuild the graph from the last good pulls either way.
"""

from __future__ import annotations

import logging
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common.db import get_conn
from ingest import loaders


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    conn = get_conn()
    results: dict[str, object] = {}
    failed = False
    try:
        for loader in loaders.ALL_LOADERS:
            name = loader.__name__
            try:
                results[name] = loader(conn)
            except Exception as exc:  # noqa: BLE001 - one bad source must not abort the rest
                failed = True
                results[name] = f"ERROR: {exc}"
                logging.getLogger("ingest_all").error("%s failed: %s", name, exc)
    finally:
        conn.close()
    print("\n=== ingest summary ===")
    for name, outcome in results.items():
        print(f"{name}: {outcome}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
