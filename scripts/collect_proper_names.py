"""Write identity/proper_names.json, the planets and stars that go by a name of their own (Dimidium
is 51 Peg b, and its star is Helvetios): ``python scripts/collect_proper_names.py``.

Run it by hand when the IAU has named more worlds, which it does every few years. NASA's table
``object_aliases`` lists every name that its archive knows, and the ones that are words stand there
in capitals. It does not say whose they are. The archive's alias service does, for one planetary
system at a time (https://exoplanetarchive.ipac.caltech.edu/docs/sysaliases.html), so this asks it
for each word that no answer has explained yet: some 250 requests, one after the other.
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.spellings import fold  # noqa: E402
from ingest.runlog import TIMEOUT_S, USER_AGENT  # noqa: E402

ARCHIVE = "https://exoplanetarchive.ipac.caltech.edu"
OUT = ROOT / "identity" / "proper_names.json"
PAUSE_S = 1.5
_WORDS = re.compile(r"[A-Z]{2,}(?: [A-Z]{2,})*")


def letters(name: str) -> str:
    """The letters of a name in capitals, which is all that the table keeps of it: "Barnard's star"
    is BARNARDS STAR there."""
    return re.sub(r"[^A-Z]", "", fold(name).upper())


def proper_words(table: str) -> list[str]:
    """The names in a CSV of the table that are words, each once."""
    names = (row[0] for row in csv.reader(io.StringIO(table)) if row)
    return sorted({n for n in names if _WORDS.fullmatch(n)})


def names_in(answer: dict, words: set[str]) -> dict[str, dict[str, list[str]]]:
    """``{"planets": {"51 Peg b": ["Dimidium"]}, "stars": {...}}`` out of one answer of the alias
    service, which writes its accents for a web page (X&oacute;lotl), and one apostrophe as an
    accent that nobody can type (Koyopa'). ``words`` is what ``letters`` makes of the table's
    words: it keeps out "alf Cen". A star without planets is no host, like Vega, and Fomalhaut is
    no other name for Fomalhaut."""
    objects = (answer.get("system") or {}).get("objects") or {}
    out: dict[str, dict[str, list[str]]] = {"planets": {}, "stars": {}}
    if not (objects.get("planet_set") or {}).get("planets"):
        return out
    for kind, (group, members) in {"planets": ("planet_set", "planets"),
                                   "stars": ("stellar_set", "stars")}.items():
        for thing in ((objects.get(group) or {}).get(members) or {}).values():
            catalog_name = thing["alias_set"]["default_name"]
            aliases = {html.unescape(a).replace("\u0315", "'")
                       for a in thing["alias_set"]["aliases"]}
            own = sorted(a for a in aliases if letters(a) in words and not re.search(r"\d", a)
                         and letters(a) != letters(catalog_name))
            if own:
                out[kind][catalog_name] = own
    return out


def _get(url: str, params: dict[str, str]) -> requests.Response:
    for wait in (5, 30, None):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT_S,
                             headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
            return r
        except requests.RequestException:
            if wait is None:
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def collect() -> dict[str, dict[str, list[str]]]:
    no_digit = " and ".join(f"resolved_name not like '%{d}%'" for d in range(10))
    table = _get(f"{ARCHIVE}/TAP/sync",
                 {"query": f"select resolved_name from object_aliases where {no_digit}",
                  "format": "csv"}).text
    open_words = {letters(w): w for w in proper_words(table)}
    if len(open_words) < 300:  # 385 of them in December 2026: an error page has none
        raise SystemExit(f"only {len(open_words)} names in the table: {table[:200]!r}")
    words = set(open_words)
    print(f"{len(words)} names to place", flush=True)
    out: dict[str, dict[str, list[str]]] = {"planets": {}, "stars": {}}
    while open_words:
        _, word = open_words.popitem()
        time.sleep(PAUSE_S)
        answer = _get(f"{ARCHIVE}/cgi-bin/Lookup/nph-aliaslookup.py", {"objname": word}).json()
        found = names_in(answer, words)
        for kind, named in found.items():
            out[kind] |= named
            for names in named.values():
                for name in names:
                    open_words.pop(letters(name), None)
    return out


def main() -> int:
    found = {kind: dict(sorted(named.items())) for kind, named in collect().items()}
    body = {"read": dt.datetime.now(dt.UTC).date().isoformat(), **found}
    OUT.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(found['planets'])} planets, {len(found['stars'])} stars")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
