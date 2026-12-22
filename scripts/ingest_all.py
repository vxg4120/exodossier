"""Run every catalog pull once, politely (20h runlog.DAILY freshness gate per endpoint): the six
Wave 1 catalogs, then what the Roman telescope has imaged.

Each loader owns its own ledger row and gets a connection of its own; a failure in one source is
logged (ingest_run.status = 'error') and does not abort the others (honest failures: ledger the
error, keep going). The exit status is 1 when any of them failed: the nightly on the server reports
a step to the owner only when it exits non-zero, and goes on to rebuild the graph from the last good
pulls either way.
"""

from __future__ import annotations

import faulthandler
import logging
import pathlib
import sys
from contextlib import closing

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from common.db import get_conn
from ingest import loaders

# Several times what the slowest night needs. A request's timeout only limits the silence between
# two pieces of an answer, so a server that sends one byte a minute would otherwise hold this
# script for ever, and with it the rebuild that the nightly runs next.
MAX_RUN_S = 3600


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # Ends the process with status 1, and says in the log where it was stuck.
    faulthandler.dump_traceback_later(MAX_RUN_S, exit=True, file=sys.__stderr__)
    results: dict[str, object] = {}
    failed: list[str] = []
    for loader in loaders.ALL_LOADERS:
        name = loader.__name__
        try:
            # its own connection, so that a statement that fails, or a database that restarts,
            # costs one source and not all that follow
            with closing(get_conn()) as conn:
                results[name] = loader(conn)
        except Exception as exc:  # noqa: BLE001 - one bad source must not abort the rest
            failed.append(name)
            results[name] = f"ERROR: {exc}"
            logging.getLogger("ingest_all").error("%s failed: %s", name, exc)
    faulthandler.cancel_dump_traceback_later()
    print("\n=== ingest summary ===")
    for name, outcome in results.items():
        print(f"{name}: {outcome}")
    if failed:
        # the nightly sends the owner every line that starts with "!!"
        print(f"!! exo sources that failed tonight: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
