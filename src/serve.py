#!/usr/bin/env python3
"""Serve the viewer locally (fetch() of data.json needs http, not file://).

Routes:
  /  and  /viewer.html  -> artifacts/viewer.html
  /data.json            -> $OUTPUT_FILE (default data/data.json)
"""
import http.server
import os
import socketserver
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", 8000))


def data_file() -> Path:
    p = Path(os.getenv("OUTPUT_FILE", "data/data.json"))
    return p if p.is_absolute() else ROOT / p


ROUTES = {
    "/": lambda: ROOT / "artifacts" / "viewer.html",
    "/viewer.html": lambda: ROOT / "artifacts" / "viewer.html",
    "/data.json": data_file,
}
TYPES = {".html": "text/html; charset=utf-8", ".json": "application/json"}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        route = ROUTES.get(self.path.split("?", 1)[0])
        path = route() if route else None
        if path is None or not path.is_file():
            self.send_error(404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[serve] {fmt % args}\n")


def main():
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((HOST, PORT), Handler) as s:
        print(f"Open http://{HOST}:{PORT}/viewer.html  (data: {data_file()})", flush=True)
        s.serve_forever()


if __name__ == "__main__":
    main()
