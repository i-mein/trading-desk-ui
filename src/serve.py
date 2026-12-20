#!/usr/bin/env python3
"""Serve the viewer locally (fetch() of data.json needs http, not file://).

Routes:
  GET  /  and  /viewer.html          -> artifacts/viewer.html
  GET  /sources                      -> JSON list of selectable data sources
  GET  /data.json?source=<id>        -> live (default) | sample | snapshot file
  POST /snapshot?source=<id>         -> copy that source to $SNAPSHOT_DIR/snapshot_<UTC>.json
  POST /fetch                        -> run src/fetch_data.py once (writes the live file)

Source ids: "live" ($OUTPUT_FILE), "sample" (assets/sample.json),
"snapshot:<file name>" (a file in $SNAPSHOT_DIR).
"""
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", 8000))
VIEWER = ROOT / "artifacts" / "viewer.html"
SAMPLE = ROOT / "assets" / "sample.json"
FETCH_SCRIPT = ROOT / "src" / "fetch_data.py"
FETCH_TIMEOUT = int(os.getenv("FETCH_TIMEOUT", 120))
fetch_lock = threading.Lock()
SNAP_RE = re.compile(r"^snapshot_\d{8}T\d{6}Z(-\d+)?\.json$")


def _path(env, default):
    p = Path(os.getenv(env, default))
    return p if p.is_absolute() else ROOT / p


def data_file() -> Path:
    return _path("OUTPUT_FILE", "data/data.json")


def snap_dir() -> Path:
    return _path("SNAPSHOT_DIR", "data/snapshots")


def resolve(source: str):
    """Map a source id to a file, or None. Snapshot names are whitelisted by regex,
    so no path outside the snapshot directory can be reached."""
    if source in ("", "live"):
        return data_file()
    if source == "sample":
        return SAMPLE
    if source.startswith("snapshot:"):
        name = source.split(":", 1)[1]
        return snap_dir() / name if SNAP_RE.match(name) else None
    return None


def list_sources():
    out = [{"id": "live", "label": f"Live ({data_file().name})"}]
    if SAMPLE.is_file():
        out.append({"id": "sample", "label": "Sample (sample.json)"})
    d = snap_dir()
    if d.is_dir():
        for p in sorted((p for p in d.iterdir() if SNAP_RE.match(p.name)), reverse=True):
            ts = datetime.strptime(p.name[9:24], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
            out.append({"id": f"snapshot:{p.name}", "label": f"Snapshot {ts:%Y-%m-%d %H:%M:%S} UTC",
                        "saved_at": ts.isoformat()})
    return out


def save_snapshot(source: str) -> str:
    src = resolve(source)
    if src is None or not src.is_file():
        raise FileNotFoundError(source)
    json.loads(src.read_text())  # refuse to snapshot a half-written / broken file
    d = snap_dir()
    d.mkdir(parents=True, exist_ok=True)
    stem = f"snapshot_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    dest, n = d / f"{stem}.json", 1
    while dest.exists():  # two clicks in the same second
        n += 1
        dest = d / f"{stem}-{n}.json"
    shutil.copyfile(src, dest)
    return dest.name


def run_fetch():
    """Run fetch_data.py once with the same interpreter. Returns (http code, result dict)."""
    if not fetch_lock.acquire(blocking=False):
        return 409, {"ok": False, "error": "a fetch is already running"}
    try:
        r = subprocess.run([sys.executable, str(FETCH_SCRIPT)], cwd=ROOT, capture_output=True,
                           text=True, timeout=FETCH_TIMEOUT)
        res = {"ok": r.returncode == 0, "returncode": r.returncode,
               "stdout": r.stdout[-4000:], "stderr": r.stderr[-4000:]}
        return (200 if res["ok"] else 500), res
    except subprocess.TimeoutExpired:
        return 504, {"ok": False, "error": f"fetch_data.py timed out after {FETCH_TIMEOUT}s"}
    finally:
        fetch_lock.release()


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body: bytes, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _source(self):
        return parse_qs(urlsplit(self.path).query).get("source", [""])[0]

    def do_GET(self):
        route = urlsplit(self.path).path
        if route in ("/", "/viewer.html"):
            return self._send(200, VIEWER.read_bytes(), "text/html; charset=utf-8")
        if route == "/sources":
            return self._json(200, list_sources())
        if route == "/data.json":
            path = resolve(self._source())
            if path is not None and path.is_file():
                return self._send(200, path.read_bytes(), "application/json")
        self.send_error(404)

    def do_POST(self):
        route = urlsplit(self.path).path
        if route == "/fetch":
            code, res = run_fetch()
            print(f"[serve] fetch -> {code}", file=sys.stderr)
            return self._json(code, res)
        if route != "/snapshot":
            return self.send_error(404)
        try:
            name = save_snapshot(self._source() or "live")
        except FileNotFoundError:
            return self._json(404, {"error": "source not found"})
        except json.JSONDecodeError:
            return self._json(409, {"error": "source file is not valid JSON"})
        print(f"[serve] saved {name}", file=sys.stderr)
        self._json(201, {"name": name, "source": f"snapshot:{name}"})

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[serve] {fmt % args}\n")


def main():
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    socketserver.ThreadingTCPServer.daemon_threads = True
    with socketserver.ThreadingTCPServer((HOST, PORT), Handler) as s:
        print(f"Open http://{HOST}:{PORT}/viewer.html  (live data: {data_file()})", flush=True)
        s.serve_forever()


if __name__ == "__main__":
    main()
