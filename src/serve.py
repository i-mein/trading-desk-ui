#!/usr/bin/env python3
"""Serve the viewer locally (fetch() of data.json needs http, not file://).

Routes:
  GET  /  and  /viewer.html          -> artifacts/viewer.html
  GET  /sources                      -> JSON list of selectable data sources
  GET  /data.json?source=<id>        -> live (default) | sample | snapshot file
  POST /snapshot?source=<id>         -> copy that source to $SNAPSHOT_DIR/snapshot_<UTC>.json
  POST /fetch                        -> run src/fetch_data.py once (writes the live file)
  GET  /status                       -> auto-fetch state, last fetch result, configured exchanges
  POST /auto?enabled=0|1&interval=<s> -> turn the built-in auto-fetch on/off, change its interval

The server runs fetch_data.py itself every $REFRESH_SECONDS while auto-fetch is on
(default on when at least one exchange is configured), so no second terminal is needed.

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
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import load_dotenv

import fetch_data  # same folder; only used to list configured exchanges

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", 8000))
VIEWER = ROOT / "artifacts" / "viewer.html"
SAMPLE = ROOT / "assets" / "sample.json"
ICONS = ROOT / "assets" / "icons"          # coin icons: <symbol>.svg or .png, lower case
ICON_RE = re.compile(r"^/icons/([a-z0-9]{1,15}\.(svg|png))$")
ICON_TYPES = {"svg": "image/svg+xml", "png": "image/png"}
FETCH_SCRIPT = ROOT / "src" / "fetch_data.py"
FETCH_TIMEOUT = int(os.getenv("FETCH_TIMEOUT", 120))
MIN_INTERVAL, MAX_INTERVAL = 5, 3600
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


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Fetcher:
    """Runs fetch_data.py as a subprocess, on demand (Fetch now) and on a timer (auto-fetch).
    One fetch at a time; the last result is kept for /status."""

    def __init__(self):
        self.lock = threading.Lock()       # held while a fetch runs
        self.state_lock = threading.Lock()  # guards the fields below
        self.wake = threading.Event()
        self.interval = min(max(int(os.getenv("REFRESH_SECONDS", 15)), MIN_INTERVAL), MAX_INTERVAL)
        want = os.getenv("AUTO_FETCH", "1").lower() not in ("0", "false", "no")
        self.auto = want and bool(fetch_data.configured())
        self.last = None  # {"at", "ok", "code", "error", "log"}
        self.next_at = time.time()  # first auto run right after start

    def status(self):
        with self.state_lock:
            return {"auto": self.auto, "interval": self.interval, "running": self.lock.locked(),
                    "configured": fetch_data.configured(), "last": self.last,
                    "next_in": max(0, round(self.next_at - time.time())) if self.auto else None}

    def set_auto(self, enabled=None, interval=None):
        with self.state_lock:
            if interval is not None:
                self.interval = min(max(int(interval), MIN_INTERVAL), MAX_INTERVAL)
            if enabled is not None:
                if enabled and not fetch_data.configured():
                    raise ValueError("no exchange configured in .env")
                self.auto = bool(enabled)
            self.next_at = time.time() + (0 if enabled else self.interval)
        self.wake.set()

    def run(self):
        """Run one fetch. Returns (http code, result dict)."""
        if not fetch_data.configured():
            return 400, {"ok": False, "error": "no exchange configured in .env: nothing fetched, "
                                               "live data left unchanged"}
        if not self.lock.acquire(blocking=False):
            return 409, {"ok": False, "error": "a fetch is already running"}
        try:
            r = subprocess.run([sys.executable, str(FETCH_SCRIPT)], cwd=ROOT, capture_output=True,
                               text=True, timeout=FETCH_TIMEOUT)
            log = [l for l in (r.stderr + r.stdout).splitlines() if l.strip()][-20:]
            errors = [l for l in log if l.startswith("[error]")]
            res = {"ok": r.returncode == 0, "returncode": r.returncode, "log": log,
                   "error": None if r.returncode == 0 else (log[-1] if log else f"exit {r.returncode}"),
                   "exchange_errors": errors}
            code = 200 if res["ok"] else 500
        except subprocess.TimeoutExpired:
            res = {"ok": False, "error": f"fetch_data.py timed out after {FETCH_TIMEOUT}s", "log": [],
                   "exchange_errors": []}
            code = 504
        finally:
            self.lock.release()
        with self.state_lock:
            self.last = {"at": _now(), "ok": res["ok"] and not res["exchange_errors"],
                         "code": code, "error": res["error"] or "; ".join(res["exchange_errors"]) or None,
                         "log": res["log"]}
            self.next_at = time.time() + self.interval
        return code, res

    def loop(self):
        while True:
            with self.state_lock:
                due = self.auto and time.time() >= self.next_at
                wait = max(0.5, self.next_at - time.time()) if self.auto else None
            if due:
                code, res = self.run()
                print(f"[auto] fetch -> {code}" + (f" ({res.get('error')})" if code != 200 else ""),
                      file=sys.stderr, flush=True)
                continue
            self.wake.wait(wait)
            self.wake.clear()


fetcher = Fetcher()


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body: bytes, ctype, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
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
        if route == "/status":
            return self._json(200, fetcher.status())
        if route == "/icons":  # which coins have an icon, so the viewer only asks for those
            names = sorted(p.name for p in ICONS.iterdir() if ICON_RE.match("/icons/" + p.name)) if ICONS.is_dir() else []
            return self._json(200, names)  # file names, e.g. "btc.svg", "based.png"
        m = ICON_RE.match(route)
        if m and (ICONS / m.group(1)).is_file():
            return self._send(200, (ICONS / m.group(1)).read_bytes(), ICON_TYPES[m.group(2)],
                              cache="public, max-age=86400")
        if route == "/data.json":
            path = resolve(self._source())
            if path is not None and path.is_file():
                return self._send(200, path.read_bytes(), "application/json")
        self.send_error(404)

    def do_POST(self):
        route = urlsplit(self.path).path
        if route == "/fetch":
            code, res = fetcher.run()
            print(f"[serve] fetch -> {code}", file=sys.stderr)
            return self._json(code, res)
        if route == "/auto":
            q = parse_qs(urlsplit(self.path).query)
            try:
                en = q.get("enabled", [None])[0]
                iv = q.get("interval", [None])[0]
                fetcher.set_auto(None if en is None else en in ("1", "true"),
                                 None if iv is None else int(iv))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            return self._json(200, fetcher.status())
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
    threading.Thread(target=fetcher.loop, name="auto-fetch", daemon=True).start()
    with socketserver.ThreadingTCPServer((HOST, PORT), Handler) as s:
        print(f"Open http://{HOST}:{PORT}/viewer.html  (live data: {data_file()})", flush=True)
        st = fetcher.status()
        if not st["configured"]:
            print("No exchange configured in .env: auto-fetch off, Fetch now disabled.", flush=True)
        else:
            print(f"Exchanges: {', '.join(st['configured'])} · auto-fetch "
                  f"{'every ' + str(st['interval']) + 's' if st['auto'] else 'off'}", flush=True)
        s.serve_forever()


if __name__ == "__main__":
    main()
