import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import pytest

from searchjobs.browser import Browser


class Site:
    """A small website on localhost. pages maps a path to HTML or (status, HTML)."""

    def __init__(self):
        self.pages = {}
        self.redirects = {}
        self.requests = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = unquote(urlsplit(self.path).path)
                site.requests.append(unquote(self.path))
                if path in site.redirects:
                    self.send_response(302)
                    self.send_header("Location", site.redirects[path])
                    self.end_headers()
                    return
                page = site.pages.get(path, (404, "<title>Page not found</title>"))
                status, body = page if isinstance(page, tuple) else (200, page)
                data = ("<!DOCTYPE html><meta charset=utf-8>" + body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def make_site():
    sites = []

    def make(pages=None):
        site = Site()
        site.pages.update(pages or {})
        sites.append(site)
        return site

    yield make
    for site in sites:
        site.close()


@pytest.fixture(scope="module")
def browser():
    with Browser(headless=True, log=lambda message: None) as instance:
        yield instance
