"""The pictures shared links preview with: GET /og/target/{ident}.png for a planet, /og/roman.png
for the Roman page.

Drawn on request by api/share_card.py from what the page's own head is written from
(api/entity_head.py, api/roman.py), which is cached, so a card costs a database read only when the
page itself has not been asked for lately. The head names the card with ``?v=`` and the card's
version, which changes when the card would look different; anything may therefore keep a copy for
a day.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from urllib.parse import urlsplit

import anyio
import anyio.to_thread
from anyio.lowlevel import RunVar
from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from api import entity_head, roman, share_card
from api.seo import site_origin

log = logging.getLogger("api.share")

router = APIRouter(include_in_schema=False)

_KEEP = {"cache-control": "public, max-age=86400"}
# Drawing one takes some 100 ms of a core. Two at a time leaves the rest of the machine to the
# pages while a crawler sweeps the cards, and gives up no threads the JSON endpoints use.
_THREADS = 2
_limiter: RunVar[anyio.CapacityLimiter] = RunVar("exo_share_limiter")


class _Recent:
    """The last few cards drawn: one share is fetched by several scrapers within seconds."""

    def __init__(self, max_entries: int = 64):
        self._max = max_entries
        self._items: OrderedDict[str, bytes] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> bytes | None:
        with self._lock:
            png = self._items.get(key)
            if png is not None:
                self._items.move_to_end(key)
            return png

    def put(self, key: str, png: bytes) -> None:
        with self._lock:
            self._items[key] = png
            while len(self._items) > self._max:
                self._items.popitem(last=False)


recent = _Recent()


def _site_card() -> Response:
    """The database could not be asked: the site's own card, and nobody should remember it."""
    return RedirectResponse("/og.png", status_code=302, headers={"cache-control": "no-store"})


def _picture(version: str, if_none_match: str | None, draw: Callable[[str], bytes]) -> Response:
    """``draw``: the card as a PNG, given the host to print on it."""
    headers = {**_KEEP, "etag": f'"{version}"'}
    if if_none_match and version in if_none_match:
        return Response(status_code=304, headers=headers)
    png = recent.get(version)
    if png is None:
        png = draw(urlsplit(site_origin()).netloc)
        recent.put(version, png)
    return Response(png, media_type="image/png", headers=headers)


def _target_card(if_none_match: str | None, ident: str) -> Response:
    facts = entity_head.facts_for(ident)
    if facts is None:
        return _site_card()
    if facts is entity_head.MISSING:
        return Response("no such planet\n", status_code=404, media_type="text/plain",
                        headers={"cache-control": "public, max-age=300"})
    card = share_card.card_for(facts)
    return _picture(share_card.version(card), if_none_match,
                    lambda host: share_card.draw(card, host))


def _roman_card(if_none_match: str | None) -> Response:
    try:
        card = share_card.roman_card(roman.cached_summary())
        field = roman.cached_sky()["fields"][0]
    except Exception:
        log.warning("the Roman card could not be read; sending the site's own", exc_info=True)
        return _site_card()
    if card is None:
        return _site_card()
    return _picture(share_card.version(card), if_none_match,
                    lambda host: share_card.draw_roman(card, field, host))


async def _in_thread(request: Request, card: Callable[..., Response], *args: str) -> Response:
    try:
        limiter = _limiter.get()
    except LookupError:
        limiter = anyio.CapacityLimiter(_THREADS)
        _limiter.set(limiter)
    return await anyio.to_thread.run_sync(
        card, request.headers.get("if-none-match"), *args, limiter=limiter
    )


@router.api_route("/og/target/{ident}.png", methods=["GET", "HEAD"])
async def target_card(ident: str, request: Request) -> Response:
    return await _in_thread(request, _target_card, ident)


@router.api_route("/og/roman.png", methods=["GET", "HEAD"])
async def roman_card(request: Request) -> Response:
    return await _in_thread(request, _roman_card)
