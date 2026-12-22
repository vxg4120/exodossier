"""HEAD is answered as GET is, without the body, wherever the app routes GET alone
(api/head_method.py). No database: the sitemap's list is replaced."""

import asyncio
import warnings

warnings.filterwarnings("ignore", message=r"Using `httpx`")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.head_method import HeadMethod  # noqa: E402
from api.main import app  # noqa: E402
from api.routers import sitemap  # noqa: E402

pytestmark = pytest.mark.filterwarnings(r"ignore:Using `httpx`")


@pytest.mark.parametrize(("path", "status", "content_type"), [
    ("/robots.txt", 200, "text/plain"), ("/sitemap.xml", 200, "application/xml"),
    ("/sitemap-9.xml", 404, "application/json"), ("/api/health", 200, "application/json"),
    ("/api/attribution", 200, "application/json"), ("/api/nothing", 404, "application/json"),
])
def test_head_says_what_get_would(monkeypatch, path, status, content_type):
    monkeypatch.setattr(sitemap, "_paths", lambda: (sitemap.static_paths(), True))
    client = TestClient(app)
    get, head = client.get(path), client.head(path)
    assert (head.status_code, get.status_code) == (status, status)
    assert head.headers["content-type"].startswith(content_type)
    assert dict(head.headers) == dict(get.headers)  # Content-Length too: the size GET would send


def _sent(asgi_app, method: str, path: str) -> list[dict]:
    """Every message the app sends for one request, as the server would see them."""
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(asgi_app({"type": "http", "method": method, "path": path}, receive, send))
    return sent


async def _streamed(scope, receive, send):
    """Answers in two parts, and names the method it was called with."""
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-length", b"6"), (b"x-method", scope["method"].encode())]})
    await send({"type": "http.response.body", "body": b"abc", "more_body": True})
    await send({"type": "http.response.body", "body": b"def"})


def test_no_part_of_a_streamed_body_is_sent():
    start, *body = _sent(HeadMethod(_streamed), "HEAD", "/api/stats")
    assert start["headers"] == [(b"content-length", b"6"), (b"x-method", b"GET")]
    assert body == [{"type": "http.response.body", "body": b"", "more_body": False}]


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/stats"), ("OPTIONS", "/api/stats"),
    # pages and static files answer HEAD themselves
    ("HEAD", "/"), ("HEAD", "/target/K2-18%20b"), ("HEAD", "/apis"), ("HEAD", "/robots.txt.bak"),
])
def test_every_other_request_passes_untouched(method, path):
    start, *body = _sent(HeadMethod(_streamed), method, path)
    assert start["headers"][1] == (b"x-method", method.encode())
    assert [m["body"] for m in body] == [b"abc", b"def"]
