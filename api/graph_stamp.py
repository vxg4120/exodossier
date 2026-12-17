"""Notice a graph rebuild, so what is cached from the old graph is dropped with it.

identity/build.py rebuilds the derived graph from scratch (``TRUNCATE ... RESTART IDENTITY``),
so after a rebuild a numeric candidate_id can name a different planet, a TOI that is new tonight
resolves for the first time, and which of two same-name twins owns a name can change. The page
heads (api/entity_head.py), the famous planets (api/famous.py) and the sitemap
(api/routers/sitemap.py) are cached for longer than that is tolerable, so they subscribe here.

The stamp is ``api.queries.graph_stamp``: one primary-key read. ``claim`` hands the check to one
caller per ``CHECK_S``; that caller reads the stamp on a connection it already holds or opens a
bounded one, and ``observe`` calls every listener when the stamp moved. A failed check (the
database down, or locked by the rebuild itself) keeps the previous stamp and is retried after the
same interval, so it costs one bounded attempt a minute, not one per request.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger("api.graph_stamp")

CHECK_S = 60.0


class GraphStamp:
    def __init__(self, check_s: float = CHECK_S):
        self.check_s = check_s
        self.value: str | None = None
        self._checked = float("-inf")
        self._lock = threading.Lock()
        self._listeners: list[Callable[[], None]] = []

    def on_change(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def claim(self) -> bool:
        """True for the one caller that should read the stamp now."""
        with self._lock:
            now = time.monotonic()
            if now - self._checked < self.check_s:
                return False
            self._checked = now
            return True

    def observe(self, stamp: str | None) -> bool:
        """Record the stamp just read; when it moved since the last one, tell every listener.
        The first stamp a process reads is only recorded: nothing it cached predates it by more
        than one check."""
        with self._lock:
            previous, self.value = self.value, stamp
        changed = previous is not None and stamp != previous
        if changed:
            log.info("graph rebuilt (%s -> %s); dropping cached heads and sitemap", previous,
                     stamp)
            for listener in self._listeners:
                try:
                    listener()
                except Exception:
                    log.exception("graph stamp listener failed")
        return changed

    def check(self) -> None:
        """Read the stamp on a bounded connection of its own if a check is due."""
        if not self.claim():
            return
        from api.deps import bounded_db
        from api.queries import graph_stamp

        try:
            with bounded_db() as conn:
                stamp = graph_stamp(conn)
        except Exception:
            log.warning("graph stamp: could not read it; keeping the previous one", exc_info=True)
            return
        self.observe(stamp)

    def reset(self) -> None:
        with self._lock:
            self.value = None
            self._checked = float("-inf")


graph = GraphStamp()
