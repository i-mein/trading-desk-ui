#!/usr/bin/env python3
"""Offline smoke test: no exchange APIs are called.

1. Validates the example data/sample.json against the schema the viewer expects.
2. Runs fetch_data.build() with every source disabled and network blocked.
3. Starts serve.py on a free port (temp live file + temp snapshot dir) and checks
   /viewer.html, /data.json, /sources, POST /snapshot and POST /fetch.

Run:  uv run python scripts/smoke_test.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "data" / "sample.json"
SAMPLE = EXAMPLE
failures = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        failures.append(msg)


def validate(d, label):
    print(f"[schema] {label}")
    check(d.get("schema_version") == 1, "schema_version == 1")
    for k in ("generated_at", "totals", "accounts", "positions", "limit_orders"):
        check(k in d, f"has '{k}'")
    acc_ids = {a["id"] for a in d.get("accounts", [])}
    for a in d.get("accounts", []):
        for k in ("id", "name", "currency", "equity", "available_balance", "unrealized_pnl", "status"):
            check(k in a, f"account {a.get('id')} has '{k}'")
    for p in d.get("positions", []):
        tag = f"position {p.get('symbol')}"
        for k in ("exchange", "symbol", "side", "entry_price", "mark_price", "unrealized_pnl"):
            check(p.get(k) is not None, f"{tag} has '{k}'")
        check(p.get("side") in ("long", "short"), f"{tag} side is long/short")
        check(p.get("exchange") in acc_ids, f"{tag} exchange matches an account")
        sl, tp, en = p.get("stop_loss"), p.get("take_profit"), p.get("entry_price")
        if sl is not None and tp is not None and en is not None:
            ok = sl < tp if p["side"] == "long" else sl > tp
            check(ok, f"{tag} SL/TP on correct sides for {p['side']}")
    for o in d.get("limit_orders", []):
        tag = f"order {o.get('symbol')}"
        for k in ("exchange", "symbol", "side", "limit_price"):
            check(o.get(k) is not None, f"{tag} has '{k}'")
        if o.get("mark_price") and o.get("distance_pct") is not None:
            calc = abs(o["limit_price"] - o["mark_price"]) / o["mark_price"] * 100
            if abs(calc - o["distance_pct"]) > 0.05:  # hand-written examples may round mark_price
                print(f"  warn {tag} distance_pct {o['distance_pct']} vs {calc:.2f} from limit/mark")
    t = d.get("totals", {})
    check(t.get("open_positions") == len(d.get("positions", [])), "totals.open_positions matches")
    check(t.get("pending_orders") == len(d.get("limit_orders", [])), "totals.pending_orders matches")


def offline_build():
    print("[fetch] build() with all sources disabled, network blocked")
    for k in ("BLOFIN_API_KEY", "BLOFIN_API_SECRET", "BLOFIN_PASSPHRASE", "HYPERLIQUID_ADDRESS", "GMGN_MANUAL_FILE"):
        os.environ[k] = ""  # load_dotenv does not override existing vars
    sys.path.insert(0, str(ROOT / "src"))
    import requests
    import fetch_data

    def blocked(*a, **kw):
        raise AssertionError("network call attempted in smoke test")
    requests.get = requests.post = blocked
    d = fetch_data.build()
    check(d["accounts"] == [] and d["positions"] == [], "no sources -> empty payload, no network")
    validate(d, "build() output")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def post(url):
    req = urllib.request.Request(url, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def serve_check():
    port = free_port()
    print(f"[serve] serve.py on :{port} (temp live file + temp snapshot dir)")
    tmp = Path(tempfile.mkdtemp(prefix="desk-smoke-"))
    live = tmp / "live.json"
    live.write_text(EXAMPLE.read_text())
    env = {**os.environ, "PORT": str(port), "HOST": "127.0.0.1", "OUTPUT_FILE": str(live),
           "SNAPSHOT_DIR": str(tmp / "snapshots"),
           # blank credentials so the /fetch subprocess skips every exchange (no network)
           "BLOFIN_API_KEY": "", "BLOFIN_API_SECRET": "", "BLOFIN_PASSPHRASE": "",
           "HYPERLIQUID_ADDRESS": "", "GMGN_MANUAL_FILE": ""}
    proc = subprocess.Popen([sys.executable, str(ROOT / "src" / "serve.py")], env=env,
                            stdout=subprocess.DEVNULL, stderr=None if os.getenv("SMOKE_DEBUG") else subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                get(base + "/"); break
            except OSError:
                time.sleep(0.1)
        st, ct, body = get(base + "/viewer.html")
        check(st == 200 and "text/html" in ct, "/viewer.html -> 200 text/html")
        for el in ('id="src"', 'id="snap"', 'id="fetch"'):
            check(el.encode() in body, f"viewer has {el}")
        st, ct, body = get(base + "/data.json?t=1")
        check(st == 200 and "json" in ct, "/data.json -> 200 application/json")
        check(json.loads(body) == json.loads(EXAMPLE.read_text()), "/data.json (live) serves OUTPUT_FILE")

        ids = [s["id"] for s in json.loads(get(base + "/sources")[2])]
        check(ids[:2] == ["live", "sample"], f"/sources lists live + sample ({ids})")
        body = get(base + "/data.json?source=sample")[2]
        check(json.loads(body) == json.loads(SAMPLE.read_text()), "?source=sample serves data/sample.json")

        code, res = post(base + "/snapshot?source=live")
        name = res.get("name", "")
        check(code == 201 and name.startswith("snapshot_"), f"POST /snapshot -> 201 {name}")
        check((tmp / "snapshots" / name).is_file(), "snapshot file written to SNAPSHOT_DIR")
        ids = [s["id"] for s in json.loads(get(base + "/sources")[2])]
        check(f"snapshot:{name}" in ids, "snapshot appears in /sources")
        body = get(base + f"/data.json?source=snapshot:{name}")[2]
        check(json.loads(body) == json.loads(EXAMPLE.read_text()), "snapshot serves copied data")
        code2, res2 = post(base + "/snapshot?source=live")
        check(code2 == 201 and res2.get("name") != name, "second snapshot same second gets unique name")

        code, res = post(base + "/fetch")
        check(code == 200 and res.get("ok"), f"POST /fetch runs fetch_data.py (rc={res.get('returncode')})")
        check("[skip] blofin" in res.get("stderr", ""), "fetch skipped unconfigured exchanges")
        check(json.loads(live.read_text())["accounts"] == [], "fetch rewrote the live file (temp)")

        for bad in ("/../.env", "/data.json?source=snapshot:../../.env", "/data.json?source=nope"):
            try:
                get(base + bad); check(False, f"{bad} -> 404")
            except urllib.error.HTTPError as e:
                check(e.code == 404, f"{bad} -> 404")
        check(post(base + "/snapshot?source=snapshot:../x.json")[0] == 404, "snapshot of bad source -> 404")
    finally:
        proc.terminate(); proc.wait(5)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    validate(json.loads(EXAMPLE.read_text()), str(EXAMPLE.relative_to(ROOT)))
    offline_build()
    serve_check()
    print(f"\n{'PASSED' if not failures else f'FAILED ({len(failures)})'}")
    sys.exit(1 if failures else 0)
