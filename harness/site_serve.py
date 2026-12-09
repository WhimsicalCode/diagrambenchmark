"""Serve the built site (web/dist) to a few people on the tailnet, through Tailscale Serve.

    uv run -m harness.site_serve [--port 4322]      then: tailscale serve --bg 4322

Tailscale Serve forwards each request with the visitor's identity (the Tailscale-User-Login
header). Only the logins listed in <private dir>/site-viewers (one per line) get the site; anyone
else on the tailnet gets 403. Requests from this machine itself (no Tailscale header) pass, so it
can be checked locally. The export's files are served under /data/ from <data dir>/site.
"""

import argparse
import http.server
import mimetypes
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from harness.claude import PRIVATE_DIR
from harness.run import DATA_DIR, ROOT

DIST = ROOT / "web" / "dist"
SITE_DATA = Path(os.environ.get("TDB_SITE_DATA", DATA_DIR / "site"))


def viewers():
    path = PRIVATE_DIR / "site-viewers"
    return {line.strip().lower() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")} \
        if path.exists() else set()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # one line per request: who, what, answer
        who = self.headers.get("Tailscale-User-Login") or "local"
        print(f"{who} {self.command} {self.path} {args[1] if len(args) > 1 else ''}", flush=True)

    def do_GET(self):
        login = (self.headers.get("Tailscale-User-Login") or "").lower()
        if login and login not in viewers():
            return self.reply(403, b"Not shared with you. Ask David for access.\n", "text/plain")
        path = unquote(urlparse(self.path).path)
        if path.startswith("/data/"):
            base, rel = SITE_DATA, path[len("/data/"):]
        else:
            base, rel = DIST, path.lstrip("/")
        target = (base / rel).resolve()
        if not str(target).startswith(str(base.resolve())):
            return self.reply(404, b"Not found\n", "text/plain")
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            return self.reply(404, b"Not found\n", "text/plain")
        self.reply(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] or "application/octet-stream")

    def reply(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=4322)
    args = parser.parse_args()
    if not DIST.exists():
        raise SystemExit("No web/dist: run `cd web && npm run build` first")
    print(f"Serving web/dist on 127.0.0.1:{args.port} to {len(viewers())} viewer(s) on the tailnet", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
