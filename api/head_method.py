"""HEAD for what the app routes for GET alone: the API, robots.txt, the sitemaps and the feed.

FastAPI answers only the methods a route names, so a HEAD fell through to the SPA mount and got
its 404. Link checkers, uptime monitors and some crawlers ask with HEAD first, and were told that
the sitemap and every API address do not exist.
"""

from __future__ import annotations

import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_PATHS = re.compile(r"/robots\.txt|/sitemap[^/]*\.xml|/papers\.xml|/api(/.*)?")


class HeadMethod:
    """ASGI middleware: runs such a request as a GET and sends its status and headers without the
    body. Content-Length stays what GET would send, which is what HEAD is asked for."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] != "http" or scope["method"] != "HEAD"
                or not _PATHS.fullmatch(scope["path"])):
            await self.app(scope, receive, send)
            return

        async def without_body(message: Message) -> None:
            if message["type"] != "http.response.body":
                await send(message)
            elif not message.get("more_body", False):
                # a streamed body comes in parts: one empty part when the last of them has gone by
                await send({"type": "http.response.body", "body": b"", "more_body": False})

        await self.app({**scope, "method": "GET"}, receive, without_body)
