"""Move the site to a new origin in one command: ``python scripts/set_origin.py https://new.domain``.

``web/public/seo-routes.json`` ``site.origin`` is the one source of truth for where ExoDossier is
served. Everything computed at run time reads it: the server-rendered heads (api/seo.py,
api/entity_head.py), robots.txt and the sitemap (api/routers/sitemap.py) and the client's
canonicals (web/src/seo.ts). A few files must still spell the origin out, because they are read
by something that runs neither (the raw ``web/index.html`` a crawler or view-source sees, its
JSON-LD, the README). This script rewrites every copy of the current origin in those files,
records the old origin under ``site.former_origins``, and prints what it changed.
``tests/test_origin.py`` fails while any copy disagrees with the table, so a hand edit that
misses one is caught in CI.

What it does not touch, on purpose:
  * the author entity ``https://vibcreates.com/#vib`` and any other vibcreates.com URL, which
    stay where they are when the apps move;
  * the satellite app's origin, which is configuration (ORBITAL_ORIGIN, api/queries.py);
  * docs/ and tasks/, which are dated records of what was true when they were written;
  * the reverse proxy (the Caddyfile lives in the orbital repo's deploy/), DNS, and the redirect
    from the old host, which are deploy steps.

Modes:
  (default)   rewrite the files and print one line per file changed.
  --dry-run   print the same lines and change nothing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
TABLE = Path("web/public/seo-routes.json")

# Where a copy of the origin may live, relative to the repo root: files, or directories walked
# for the suffixes below. tests/ is scanned too: a test that hardcodes the origin would otherwise
# fail the day after the switch.
SCAN = (
    "README.md",
    ".env.example",
    "web/index.html",
    "web/public",
    "web/src",
    "api",
    "mcp",
    "tests",
)
SUFFIXES = {".html", ".json", ".ts", ".tsx", ".py", ".md", ".txt", ".example"}
SKIP_DIRS = {"node_modules", "dist", "__pycache__", ".pytest_cache"}


def normalize_origin(raw: str) -> str:
    """``https://host`` with a lowercase host and no trailing slash; ValueError otherwise.

    An origin is a scheme and a host (and a port, if any): no path, query, fragment or userinfo,
    because every caller appends paths to it."""
    value = raw.strip().rstrip("/")
    parts = urlsplit(value)
    if parts.scheme != "https":
        raise ValueError(f"{raw!r}: the origin must start with https://")
    if not parts.hostname or "." not in parts.hostname:
        raise ValueError(f"{raw!r}: no host name")
    if parts.path or parts.query or parts.fragment or parts.username or parts.password:
        raise ValueError(f"{raw!r}: an origin is a scheme and a host, nothing after it")
    if not re.fullmatch(r"[a-z0-9.-]+", parts.hostname):
        raise ValueError(f"{raw!r}: the host must be plain ASCII (punycode an IDN first)")
    port = f":{parts.port}" if parts.port else ""
    return f"https://{parts.hostname}{port}"


def origin_pattern(origin: str) -> re.Pattern[str]:
    """``origin`` as a whole origin: not the prefix of a longer host (exo.vibcreates.com.evil)
    nor the same host on another port."""
    return re.compile(re.escape(origin) + r"(?![A-Za-z0-9.\-]|:\d)")


def current_origin(root: Path = ROOT) -> str:
    return json.loads((root / TABLE).read_text(encoding="utf-8"))["site"]["origin"].rstrip("/")


def scanned_files(root: Path = ROOT) -> Iterator[Path]:
    """Every file that may carry a copy of the origin, in a stable order."""
    for entry in SCAN:
        path = root / entry
        if path.is_file():
            yield path
        elif path.is_dir():
            for p in sorted(path.rglob("*")):
                if (
                    p.is_file()
                    and p.suffix in SUFFIXES
                    and not SKIP_DIRS.intersection(p.relative_to(root).parts)
                ):
                    yield p


def plan(old: str, new: str, root: Path = ROOT) -> list[tuple[Path, int, str]]:
    """(file, copies replaced, new text) for each file that carries ``old``."""
    pattern = origin_pattern(old)
    out = []
    for path in scanned_files(root):
        text = path.read_text(encoding="utf-8")
        updated, n = pattern.subn(new, text)
        if path == root / TABLE:
            updated = _record_former(updated, old, new)
            n = max(n, 1)
        if n:
            out.append((path, n, updated))
    return out


def _record_former(table_text: str, old: str, new: str) -> str:
    """The table with ``old`` appended to ``site.former_origins`` (and ``new`` taken out of it,
    when moving back). Kept so the test can check no copy of a retired origin survives."""
    table = json.loads(table_text)
    site = table["site"]
    site["origin"] = new
    former = [o for o in site.get("former_origins", []) if o not in (old, new)]
    site["former_origins"] = [*former, old]
    return json.dumps(table, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("origin", help="the new origin, e.g. https://exodossier.org")
    parser.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    args = parser.parse_args(argv)
    try:
        new = normalize_origin(args.origin)
    except ValueError as exc:
        print(f"set_origin: {exc}", file=sys.stderr)
        return 2
    old = current_origin(root)
    if new == old:
        print(f"set_origin: the site is already at {new}; nothing to do")
        return 0
    changes = plan(old, new, root)
    for path, n, updated in changes:
        print(f"{path.relative_to(root)}: {n} {'copy' if n == 1 else 'copies'}")
        if not args.dry_run:
            path.write_text(updated, encoding="utf-8")
    verb = "would move" if args.dry_run else "moved"
    print(f"set_origin: {verb} {old} -> {new} in {len(changes)} files")
    if not args.dry_run:
        print(
            "Next: redraw the share card, which prints the address (python scripts/make_og.py), "
            "rebuild the web (pnpm build), restart the API, point DNS and the reverse proxy at "
            "the new host, and redirect the old one."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
