#!/usr/bin/env python3
"""Offline smoke test: no exchange APIs are called.

1. Validates the example assets/sample.json against the schema the viewer expects.
2. Runs fetch_data.build() with every source disabled and network blocked.
3. Starts serve.py on a free port (temp live file + temp snapshot dir) and checks
   /viewer.html, /data.json, /sources, POST /snapshot, POST /fetch, /status and the
   built-in auto-fetch (via a local GMGN JSON file, so still no network).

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
EXAMPLE = ROOT / "assets" / "sample.json"
SAMPLE = EXAMPLE
failures = []
CRED_VARS = ("BLOFIN_API_KEY", "BLOFIN_API_SECRET", "BLOFIN_PASSPHRASE", "OKX_API_KEY", "OKX_API_SECRET",
             "OKX_PASSPHRASE", "HYPERLIQUID_ADDRESS", "GMGN_MANUAL_FILE")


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
    for k in CRED_VARS:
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
    okx_mapping(fetch_data)
    blofin_mapping(fetch_data)


class FakeResp:
    def __init__(self, j): self.j = j
    def raise_for_status(self): pass
    def json(self): return self.j


def blofin_mapping(fetch_data):
    """BloFin.fetch() against canned responses: contract sizes converted to coins."""
    print("[blofin] fetch() with canned API responses")
    data = {
        "/api/v1/account/balance": {"totalEquity": "2000", "details": [{"currency": "USDT", "available": "1500"}]},
        "/api/v1/account/positions": [
            {"instId": "BTC-USDT", "positionSide": "net", "positions": "5", "averagePrice": "100000",
             "markPrice": "101000", "liquidationPrice": "80000", "leverage": "10", "marginMode": "cross",
             "unrealizedPnl": "5"}],
        "/api/v1/trade/orders-pending": [
            {"instId": "ETH-USDT", "side": "buy", "orderType": "limit", "price": "3000", "size": "20",
             "reduceOnly": "false", "slTriggerPrice": "2900", "tpTriggerPrice": ""}],
        "/api/v1/trade/orders-tpsl-pending": [{"instId": "BTC-USDT", "slTriggerPrice": "98000", "tpTriggerPrice": ""}],
        "/api/v1/market/tickers": [{"instId": "BTC-USDT", "last": "101000"}, {"instId": "ETH-USDT", "last": "3100"}],
        "/api/v1/market/instruments": [{"instId": "BTC-USDT", "contractValue": "0.001"},
                                       {"instId": "ETH-USDT", "contractValue": "0.01"}],
    }

    def fake_get(url, headers=None, timeout=None):
        route = url.split("blofin.com", 1)[1].split("?")[0]
        return FakeResp({"code": "0", "data": data[route]})

    os.environ.update(BLOFIN_API_KEY="k", BLOFIN_API_SECRET="s", BLOFIN_PASSPHRASE="p",
                      BLOFIN_BASE_URL="https://openapi.blofin.com")
    fetch_data.requests.get = fake_get
    try:
        acc, pos, ords = fetch_data.BloFin().fetch()
    finally:
        for k in ("BLOFIN_API_KEY", "BLOFIN_API_SECRET", "BLOFIN_PASSPHRASE"):
            os.environ[k] = ""
    p, o = pos[0], ords[0]
    check(abs(p["size"] - 0.005) < 1e-12 and p["size_unit"] == "coin" and p["contracts"] == 5,
          "position: 5 contracts x 0.001 -> 0.005 BTC")
    check(p["stop_loss"] == 98000, "position SL from tpsl orders")
    check(abs(o["size"] - 0.2) < 1e-12 and o["stop_loss"] == 2900 and o["take_profit"] is None,
          "order: 20 x 0.01 -> 0.2 ETH, attached SL read")
    check(acc["equity"] == 2000 and acc["available_balance"] == 1500, "balance mapped")


def okx_mapping(fetch_data):
    """OKX.fetch() against canned v5 responses (shapes from the OKX v5 docs)."""
    print("[okx] fetch() with canned API responses")
    import base64, hashlib, hmac
    data = {
        "/api/v5/account/balance": [{"totalEq": "5000.5", "details": [
            {"ccy": "USDT", "availEq": "3200.25", "availBal": "3100"}, {"ccy": "BTC", "availEq": "0.1"}]}],
        "/api/v5/account/positions": [
            {"instType": "SWAP", "instId": "SOL-USDT-SWAP", "posSide": "net", "pos": "-12", "avgPx": "150",
             "markPx": "140", "liqPx": "190", "lever": "5", "mgnMode": "isolated", "upl": "120.5",
             "closeOrderAlgo": [{"slTriggerPx": "165", "tpTriggerPx": ""}]},
            {"instType": "SWAP", "instId": "ETH-USDT-SWAP", "posSide": "long", "pos": "3", "avgPx": "3000",
             "markPx": "3100", "liqPx": "2500", "lever": "3", "mgnMode": "cross", "upl": "30",
             "closeOrderAlgo": []},
            {"instType": "MARGIN", "instId": "BTC-USDT", "posSide": "net", "pos": "1", "avgPx": "1", "upl": "9"},
            {"instType": "SWAP", "instId": "DOGE-USDT-SWAP", "posSide": "net", "pos": "0", "upl": "0"}],
        "/api/v5/trade/orders-pending": [
            {"instId": "BTC-USDT-SWAP", "side": "buy", "ordType": "limit", "px": "95000", "sz": "2",
             "reduceOnly": "false", "attachAlgoOrds": [{"slTriggerPx": "90000", "tpTriggerPx": "110000"}]},
            {"instId": "BTC-USDT-SWAP", "side": "sell", "ordType": "market", "px": "", "sz": "1",
             "reduceOnly": "true"}],
        "/api/v5/trade/orders-algo-pending": [
            {"instId": "ETH-USDT-SWAP", "posSide": "long", "slTriggerPx": "2800", "tpTriggerPx": "3600"}],
        "/api/v5/market/tickers": [{"instId": "BTC-USDT-SWAP", "last": "100000"},
                                   {"instId": "SOL-USDT-SWAP", "last": "140.1"}],
        "/api/v5/public/instruments": [
            {"instId": "BTC-USDT-SWAP", "ctType": "linear", "ctVal": "0.01", "ctMult": "1"},
            {"instId": "ETH-USDT-SWAP", "ctType": "linear", "ctVal": "0.1", "ctMult": "1"},
            {"instId": "BTC-USD-SWAP", "ctType": "inverse", "ctVal": "100", "ctMult": "1"}],
    }
    calls = []

    def fake_get(url, headers=None, timeout=None):
        path = url.removeprefix("https://www.okx.com")
        calls.append((path, headers or {}))
        route = path.split("?")[0]
        rows = data[route]
        if route != "/api/v5/account/balance" and "instType=FUTURES" in path:
            rows = []  # only SWAP data in this fixture
        if route == "/api/v5/trade/orders-algo-pending" and "ordType=oco" in path:
            rows = []
        return FakeResp({"code": "0", "msg": "", "data": rows})

    os.environ.update(OKX_API_KEY="k", OKX_API_SECRET="s", OKX_PASSPHRASE="p", OKX_BASE_URL="https://www.okx.com")
    fetch_data.requests.get = fake_get
    try:
        acc, pos, ords = fetch_data.OKX().fetch()
    finally:
        for k in ("OKX_API_KEY", "OKX_API_SECRET", "OKX_PASSPHRASE"):
            os.environ[k] = ""

    check(acc["id"] == "okx" and acc["equity"] == 5000.5, "account equity from totalEq")
    check(acc["available_balance"] == 3200.25, "available = stablecoin availEq")
    by = {p["symbol"]: p for p in pos}
    check(set(by) == {"SOL_USDT", "ETH_USDT"}, f"SWAP positions only, zero size dropped ({sorted(by)})")
    sol, eth = by.get("SOL_USDT", {}), by.get("ETH_USDT", {})
    check(sol.get("side") == "short" and sol.get("contracts") == 12, "net mode: negative pos -> short, abs size")
    check(sol.get("size_unit") == "contracts" and sol.get("size") == 12,
          "no instrument spec -> size kept in contracts and flagged")
    check(eth.get("size_unit") == "coin" and abs(eth.get("size", 0) - 0.3) < 1e-9,
          "linear: 3 contracts x ctVal 0.1 -> 0.3 ETH")
    check(sol.get("stop_loss") == 165 and sol.get("take_profit") is None, "SL from position closeOrderAlgo")
    check(eth.get("side") == "long" and eth.get("stop_loss") == 2800 and eth.get("take_profit") == 3600,
          "long/short mode + SL/TP from conditional algo order")
    check(sol.get("unrealized_pnl") == 120.5 and acc["unrealized_pnl"] == 150.5, "uPnL per position and total")
    check(len(ords) == 1 and ords[0]["symbol"] == "BTC_USDT" and ords[0]["side"] == "long",
          "limit order kept, market order dropped")
    check(abs(ords[0]["distance_pct"] - 5.0) < 1e-9, "distance_pct from ticker last (95000 vs 100000 -> 5%)")
    check(abs(ords[0]["size"] - 0.02) < 1e-12 and ords[0]["contracts"] == 2, "order: 2 contracts x 0.01 -> 0.02 BTC")
    check(ords[0]["stop_loss"] == 90000 and ords[0]["take_profit"] == 110000, "order SL/TP from attachAlgoOrds")
    q, u = fetch_data.to_coins(5, ("inverse", 100), 50000)
    check(u == "coin" and abs(q - 0.01) < 1e-12, "inverse: 5 x 100 USD at 50000 -> 0.01 BTC-equivalent")

    path, h = next(c for c in calls if c[0].startswith("/api/v5/trade/orders-pending"))
    exp = base64.b64encode(hmac.new(b"s", f"{h['OK-ACCESS-TIMESTAMP']}GET{path}".encode(),
                                    hashlib.sha256).digest()).decode()
    check(h.get("OK-ACCESS-SIGN") == exp, "signature covers timestamp + GET + path with query string")
    check(h["OK-ACCESS-TIMESTAMP"].endswith("Z") and "." in h["OK-ACCESS-TIMESTAMP"], "ISO ms UTC timestamp")
    pub = next(c for c in calls if c[0].startswith("/api/v5/market/tickers"))[1]
    check("OK-ACCESS-KEY" not in pub, "public tickers call is unsigned")
    validate({"schema_version": 1, "generated_at": "x", "accounts": [acc], "positions":
              [{**p, "exchange": "okx"} for p in pos], "limit_orders": [{**o, "exchange": "okx"} for o in ords],
              "totals": {"open_positions": len(pos), "pending_orders": len(ords)}}, "OKX output")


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


def start_server(tmp, **extra):
    """Start serve.py on a free port with a temp live file and snapshot dir, all
    exchange credentials blanked (no network). Returns (process, base url)."""
    port = free_port()
    env = {**os.environ, "PORT": str(port), "HOST": "127.0.0.1", "OUTPUT_FILE": str(tmp / "live.json"),
           "SNAPSHOT_DIR": str(tmp / "snapshots"), **{k: "" for k in CRED_VARS}, **extra}
    proc = subprocess.Popen([sys.executable, str(ROOT / "src" / "serve.py")], env=env,
                            stdout=subprocess.DEVNULL, stderr=None if os.getenv("SMOKE_DEBUG") else subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            get(base + "/"); break
        except OSError:
            time.sleep(0.1)
    return proc, base


def status(base):
    return json.loads(get(base + "/status")[2])


def serve_check():
    tmp = Path(tempfile.mkdtemp(prefix="desk-smoke-"))
    live = tmp / "live.json"
    live.write_text(EXAMPLE.read_text())
    print("[serve] no exchanges configured (temp live file + temp snapshot dir)")
    proc, base = start_server(tmp)
    try:
        st, ct, body = get(base + "/viewer.html")
        check(st == 200 and "text/html" in ct, "/viewer.html -> 200 text/html")
        for el in ('id="src"', 'id="snap"', 'id="fetch"', 'id="auto"', 'id="ivl"', 'id="rbP"', 'id="rbE"'):
            check(el.encode() in body, f"viewer has {el}")
        st, ct, body = get(base + "/data.json?t=1")
        check(st == 200 and "json" in ct, "/data.json -> 200 application/json")
        check(json.loads(body) == json.loads(EXAMPLE.read_text()), "/data.json (live) serves OUTPUT_FILE")

        ids = [s["id"] for s in json.loads(get(base + "/sources")[2])]
        check(ids[:2] == ["live", "sample"], f"/sources lists live + sample ({ids})")
        body = get(base + "/data.json?source=sample")[2]
        check(json.loads(body) == json.loads(SAMPLE.read_text()), "?source=sample serves assets/sample.json")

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

        s0 = status(base)
        check(s0["configured"] == [] and s0["auto"] is False, "no exchanges -> auto-fetch off")
        code, res = post(base + "/fetch")
        check(code == 400 and "no exchange" in res.get("error", ""), "POST /fetch refused (400) with no exchanges")
        check(json.loads(live.read_text()) == json.loads(EXAMPLE.read_text()), "live file left unchanged")
        check(post(base + "/auto?enabled=1")[0] == 400, "POST /auto?enabled=1 refused with no exchanges")

        icons = json.loads(get(base + "/icons")[2])
        check(len(icons) >= 50 and "btc.svg" in icons, f"/icons lists the coin icons ({len(icons)})")
        st, ct, body = get(base + "/icons/btc.svg")
        check(st == 200 and "svg" in ct and body.lstrip().startswith(b"<svg"), "/icons/btc.svg -> 200 image/svg+xml")

        for bad in ("/../.env", "/data.json?source=snapshot:../../.env", "/data.json?source=nope",
                    "/icons/BTC.svg", "/icons/nope.svg", "/icons/btc.gif", "/icons/README.md", "/icons/..%2f..%2f.env.svg"):
            try:
                get(base + bad); check(False, f"{bad} -> 404")
            except urllib.error.HTTPError as e:
                check(e.code == 404, f"{bad} -> 404")
        check(post(base + "/snapshot?source=snapshot:../x.json")[0] == 404, "snapshot of bad source -> 404")
    finally:
        proc.terminate(); proc.wait(5)

    # GMGN reads a local JSON file: a configured exchange that needs no network
    gmgn = tmp / "gmgn.json"
    sample = json.loads(EXAMPLE.read_text())
    gmgn.write_text(json.dumps({"account": {"equity": 1234.5, "available_balance": 1000, "unrealized_pnl": 12.5},
                                "positions": sample["positions"][:1], "limit_orders": sample["limit_orders"][:1]}))
    print("[serve] GMGN manual file configured, AUTO_FETCH=0")
    proc, base = start_server(tmp, GMGN_MANUAL_FILE=str(gmgn), AUTO_FETCH="0", REFRESH_SECONDS="5")
    try:
        s0 = status(base)
        check(s0["configured"] == ["GMGN"] and s0["auto"] is False and s0["last"] is None,
              f"status: configured GMGN, auto off ({s0['configured']}, auto={s0['auto']})")
        code, res = post(base + "/fetch")
        d = json.loads(live.read_text())
        check(code == 200 and res.get("ok"), f"POST /fetch -> 200 (rc={res.get('returncode')})")
        check([a["id"] for a in d["accounts"]] == ["gmgn"] and d["totals"]["equity"] == 1234.5,
              "fetch wrote GMGN data to the live file")
        check(any("[skip] okx" in l for l in res.get("log", [])), "fetch log lists skipped exchanges")
        last1 = status(base)["last"]
        check(bool(last1) and last1["ok"], "status.last records the manual fetch")

        code, s1 = post(base + "/auto?enabled=1&interval=5")
        check(code == 200 and s1["auto"] and s1["interval"] == 5, "POST /auto enables auto-fetch, interval 5s")
        check(post(base + "/auto?interval=1")[1]["interval"] == 5, "interval clamped to minimum 5s")
        deadline, last2 = time.time() + 15, None
        while time.time() < deadline:
            last2 = status(base)["last"]
            if last2 and last2["at"] != last1["at"]:
                break
            time.sleep(0.5)
        check(bool(last2) and last2["at"] != last1["at"] and last2["ok"], "auto-fetch ran on its own")
        code, s2 = post(base + "/auto?enabled=0")
        check(code == 200 and s2["auto"] is False and s2["next_in"] is None, "POST /auto?enabled=0 stops it")
    finally:
        proc.terminate(); proc.wait(5)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    validate(json.loads(EXAMPLE.read_text()), str(EXAMPLE.relative_to(ROOT)))
    offline_build()
    serve_check()
    print(f"\n{'PASSED' if not failures else f'FAILED ({len(failures)})'}")
    sys.exit(1 if failures else 0)
