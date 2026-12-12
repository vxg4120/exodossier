"""Per-route document metadata for the SPA shell, served from the same table the client uses.

The server hands out one ``index.html`` for every path, so without this a deep link would carry
the root title and canonical to every crawler and social scraper (none of which run the client's
JavaScript). ``render_head`` rewrites the shell's head for the requested path from
``web/public/seo-routes.json`` (``web/dist/seo-routes.json`` once built), with the same matching
rules as react-router's ``matchPath``: static segments compare case-insensitively, a trailing
slash is optional, and ``:param`` segments capture one path segment. An unmatched path gets the
catch-all entry, a ``noindex`` robots tag, no canonical, and status 404.

Pure: no I/O beyond reading the table once.
"""

from __future__ import annotations

import html
import json
import pathlib
import re
from functools import lru_cache
from typing import Any
from urllib.parse import quote

_WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
_TABLE_PATHS = (_WEB / "dist" / "seo-routes.json", _WEB / "public" / "seo-routes.json")


@lru_cache(maxsize=1)
def load_routes() -> dict[str, Any]:
    """The route table: the built copy if there is one, else the source under web/public."""
    for p in _TABLE_PATHS:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError("seo-routes.json not found under web/dist or web/public")


def _compile(pattern: str) -> re.Pattern[str]:
    parts = []
    for seg in pattern.strip("/").split("/"):
        if not seg:
            continue
        if seg.startswith(":"):
            parts.append(f"(?P<{seg[1:]}>[^/]+)")
        else:
            parts.append(re.escape(seg))
    body = "/".join(parts)
    return re.compile(rf"^/{body}/?$" if body else r"^/?$", re.IGNORECASE)


def match(path: str) -> dict[str, Any] | None:
    """The route entry for ``path`` with its ``params`` and ``canonical_path`` filled in, or
    ``None`` when nothing but the catch-all applies."""
    for entry in load_routes()["routes"]:
        pattern = entry["pattern"]
        if pattern == "*":
            continue
        m = _compile(pattern).match(path)
        if m is None:
            continue
        params = m.groupdict()
        # a param goes back out percent-encoded exactly as the client's encodeURIComponent does
        # (it leaves ! * ' ( ) bare besides the unreserved set), so "TOI-1836 b" reads %20 and
        # "Teegarden's Star b" keeps its apostrophe on both sides
        canonical_path = "/".join(
            quote(params[seg[1:]], safe="!*'()") if seg.startswith(":") else seg
            for seg in pattern.strip("/").split("/")
        )
        return {**entry, "params": params, "canonical_path": f"/{canonical_path}"}
    return None


def _catch_all() -> dict[str, Any]:
    table = load_routes()
    for entry in table["routes"]:
        if entry["pattern"] == "*":
            return entry
    return {"pattern": "*", "title": table["site"]["name"], "description": "", "noindex": True}


_TITLE = re.compile(r"<title>.*?</title>", re.S)
_ROBOTS = re.compile(r"\s*<meta\s[^>]*?\bname=\"robots\"[^>]*>", re.S)


def _tag(kind: str, attr: str, key: str) -> re.Pattern[str]:
    return re.compile(rf"<{kind}\b[^>]*?\b{attr}=\"{re.escape(key)}\"[^>]*?>", re.S)


def _set_attr(shell: str, kind: str, attr: str, key: str, target: str, value: str) -> str:
    """Set ``target="value"`` on the single ``<kind attr="key" ...>`` element in the head."""
    esc = html.escape(value, quote=True)

    def rewrite(m: re.Match[str]) -> str:
        tag = m.group(0)
        # a function replacement: entity text (a planet or facility name from the database) may
        # hold a backslash, which a replacement string would read as an escape or group reference
        return re.sub(rf"\b{target}=\"[^\"]*\"", lambda _m: f'{target}="{esc}"', tag, count=1,
                      flags=re.S)

    return _tag(kind, attr, key).sub(rewrite, shell, count=1)


def _drop(shell: str, kind: str, attr: str, key: str) -> str:
    return re.compile(rf"\s*<{kind}\b[^>]*?\b{attr}=\"{re.escape(key)}\"[^>]*?>", re.S).sub(
        "", shell, count=1
    )


def site_origin() -> str:
    """Where the site is served: the table's ``site.origin``, the one source of truth for it
    (scripts/set_origin.py moves it), without a trailing slash."""
    return load_routes()["site"]["origin"].rstrip("/")


def json_for_script(value: Any) -> str:
    """JSON safe inside a <script> element: no "</script>", no "<!--", no stray entity."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_head(
    shell: str,
    path: str,
    head: dict[str, Any] | None = None,
    missing: bool = False,
) -> tuple[str, int]:
    """The shell with its head rewritten for ``path``, and the status to serve it with.

    ``head`` (api/entity_head.compose) replaces a matched route's generic title, description and
    canonical with an entity's own and adds its JSON-LD, plus a marker naming the path it was
    rendered for, so the client leaves a head the server knows more about in place
    (web/src/seo.ts). ``missing`` says the route matched but its entity does not exist: a 404
    with noindex, like an unmatched path."""
    origin = site_origin()
    entry = match(path)
    if entry is not None and head is not None and not missing and not entry.get("noindex"):
        entry = {**entry, "title": head["title"], "description": head["description"],
                 "canonical_path": head["canonical_path"]}
    else:
        head = None
    if entry is None or missing:
        entry = {**_catch_all(), "noindex": True}
        status = 404
        canonical = None
    elif entry.get("noindex"):
        # a matched route the table keeps out of the index: served, but with no canonical and
        # the robots tag, as the client does for the same entry
        status = 200
        canonical = None
    else:
        status = 200
        cpath = entry["canonical_path"].rstrip("/")
        canonical = f"{origin}{cpath}" if cpath else f"{origin}/"

    title_tag = f"<title>{html.escape(entry['title'])}</title>"
    out = _TITLE.sub(lambda _m: title_tag, shell, count=1)
    out = _set_attr(out, "meta", "name", "description", "content", entry["description"])
    out = _set_attr(out, "meta", "property", "og:title", "content", entry["title"])
    out = _set_attr(out, "meta", "property", "og:description", "content", entry["description"])
    out = _set_attr(out, "meta", "name", "twitter:title", "content", entry["title"])
    out = _set_attr(out, "meta", "name", "twitter:description", "content", entry["description"])
    out = _fill_root(out, entry["title"], entry["description"])
    out = _ROBOTS.sub("", out)
    if canonical:
        out = _set_attr(out, "link", "rel", "canonical", "href", canonical)
        out = _set_attr(out, "meta", "property", "og:url", "content", canonical)
    else:
        out = _drop(out, "link", "rel", "canonical")
        out = _drop(out, "meta", "property", "og:url")
        out = out.replace(
            "</head>", '  <meta name="robots" content="noindex" data-route-meta="" />\n</head>', 1
        )
    if head is not None:
        marker = html.escape(path, quote=True)
        out = out.replace(
            "</head>",
            f'  <meta name="exo:head-path" content="{marker}" data-route-meta="" />\n'
            f'  <script type="application/ld+json" data-route-meta="">'
            f"{json_for_script(head['jsonld'])}</script>\n</head>",
            1,
        )
    return out, status


# ---- body prerendering ----------------------------------------------------------------------
# Crawlers that run no script (most AI crawlers, link unfurlers, plain HTTP readers) saw an empty
# <div id="root">. It is filled with the route's heading, its description and a link to every
# section a link can reach without an id. React clears the root's content on its first render,
# and the shell hides .prerender while script runs (index.html), so people never see it; what a
# crawler reads is what the route's head already says.

_ROOT_DIV = re.compile(
    r'<div id="root"(?P<attrs>[^>]*)>\s*(?:<div class="prerender">.*?<!-- /prerender --></div>)?'
    r"\s*</div>",
    re.S,
)


def _heading(site: str, title: str) -> str:
    suffix = f" · {site}"
    return title[: -len(suffix)] if title.endswith(suffix) else title


def _fill_root(shell: str, title: str, description: str) -> str:
    table = load_routes()
    site = table["site"]["name"]
    links = []
    for r in table["routes"]:
        pattern = r["pattern"]
        if pattern == "*" or r.get("noindex") or ":" in pattern:
            continue
        label = "Overview" if pattern == "/" else _heading(site, r["title"])
        links.append(
            f'<li><a href="{html.escape(pattern, quote=True)}">{html.escape(label)}</a></li>'
        )
    block = (
        '<div id="root"{attrs}><div class="prerender">'
        f"<h1>{html.escape(_heading(site, title))}</h1>"
        f"<p>{html.escape(description)}</p>"
        f'<nav aria-label="{html.escape(site, quote=True)}"><ul>{"".join(links)}</ul></nav>'
        "<!-- /prerender --></div></div>"
    )
    return _ROOT_DIV.sub(lambda m: block.replace("{attrs}", m.group("attrs"), 1), shell, count=1)
