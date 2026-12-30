# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Preview the guide locally with Cloudflare's clean URLs (/docs -> docs.html), _redirects, _headers and 404.html.
Run: python3 guide/serve.py [port]"""
import http.server
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REDIRECTS = {}
for line in (HERE / "_redirects").read_text().splitlines() if (HERE / "_redirects").exists() else []:
    parts = line.split()
    if len(parts) >= 2:
        REDIRECTS[parts[0]] = parts[1]
HEADERS = []                                     # one block, for every page (guide/build.py)
for line in (HERE / "_headers").read_text().splitlines()[1:] if (HERE / "_headers").exists() else []:
    HEADERS.append(line.strip().split(": ", 1))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE), **kwargs)

    def end_headers(self):
        for name, value in HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in REDIRECTS:
            self.send_response(301)
            self.send_header("Location", REDIRECTS[path])
            self.end_headers()
            return
        if path != "/" and "." not in path.rsplit("/", 1)[-1] and (HERE / (path.lstrip("/") + ".html")).exists():
            self.path = path + ".html"
        super().do_GET()

    def send_error(self, code, message=None, explain=None):
        page = HERE / "404.html"
        if code != 404 or not page.exists():
            return super().send_error(code, message, explain)
        body = page.read_bytes()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
