#!/usr/bin/env python3
"""Fetch positions, limit orders and equity from BloFin, OKX, Hyperliquid and GMGN
and write them to data.json (schema v1) for viewer.html."""
import base64, hashlib, hmac, json, os, sys, time, uuid
from datetime import datetime, timezone
from pathlib import Path
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
TIMEOUT = 15
f = lambda x, d=None: float(x) if x not in (None, "", "0") else d


def pct_dist(price, mark):
    return None if not price or not mark else abs(price - mark) / mark * 100


def to_coins(contracts, spec, price=None):
    """Convert an exchange size in contracts to base-coin quantity, so the viewer can
    compute risk in USD. spec = ("linear" | "inverse", coins-or-USD per contract).
    Inverse contracts are worth a fixed USD amount: coin-equivalent = USD / price.
    Returns (size, size_unit); falls back to raw contracts when the spec is unknown."""
    if contracts is None:
        return None, "coin"
    if not spec or not spec[1]:
        return contracts, "contracts"
    kind, val = spec
    if kind == "inverse":
        return (contracts * val / price, "coin") if price else (contracts, "contracts")
    return contracts * val, "coin"


# ---------------------------------------------------------------- BloFin
class BloFin:
    def __init__(self):
        self.key = os.getenv("BLOFIN_API_KEY")
        self.secret = os.getenv("BLOFIN_API_SECRET")
        self.pw = os.getenv("BLOFIN_PASSPHRASE")
        self.base = os.getenv("BLOFIN_BASE_URL", "https://openapi.blofin.com")

    def enabled(self):
        return all([self.key, self.secret, self.pw])

    def _get(self, path, params=None, private=True):
        qs = ("?" + "&".join(f"{k}={v}" for k, v in params.items())) if params else ""
        path += qs
        headers = {}
        if private:
            ts, nonce = str(int(time.time() * 1000)), str(uuid.uuid4())
            msg = f"{path}GET{ts}{nonce}"
            hexsig = hmac.new(self.secret.encode(), msg.encode(), hashlib.sha256).hexdigest().encode()
            headers = {"ACCESS-KEY": self.key, "ACCESS-SIGN": base64.b64encode(hexsig).decode(),
                       "ACCESS-TIMESTAMP": ts, "ACCESS-NONCE": nonce, "ACCESS-PASSPHRASE": self.pw}
        r = requests.get(self.base + path, headers=headers, timeout=TIMEOUT)
        r.raise_for_status()
        j = r.json()
        if j.get("code") not in ("0", 0):
            raise RuntimeError(f"BloFin {path}: {j}")
        return j["data"]

    def fetch(self):
        bal = self._get("/api/v1/account/balance")
        pos = self._get("/api/v1/account/positions")
        orders = self._get("/api/v1/trade/orders-pending")
        tpsl = self._get("/api/v1/trade/orders-tpsl-pending")
        tickers = {t["instId"]: f(t["last"]) for t in self._get("/api/v1/market/tickers", private=False)}
        # BloFin sizes are in contracts; contractValue = coins per contract
        specs = {i["instId"]: ("linear", f(i.get("contractValue")))
                 for i in self._get("/api/v1/market/instruments", private=False)}

        # SL/TP: use the position-attached TPSL orders when present
        sl_tp = {}
        for o in tpsl:
            d = sl_tp.setdefault(o["instId"], {})
            if f(o.get("slTriggerPrice")): d["sl"] = f(o["slTriggerPrice"])
            if f(o.get("tpTriggerPrice")): d["tp"] = f(o["tpTriggerPrice"])

        out_pos = []
        for p in pos:
            size = f(p["positions"], 0)
            if not size: continue
            net = p.get("positionSide", "net")
            side = p.get("positionSide") if net in ("long", "short") else ("long" if size > 0 else "short")
            s = sl_tp.get(p["instId"], {})
            qty, unit = to_coins(abs(size), specs.get(p["instId"]))
            out_pos.append({
                "symbol": p["instId"].replace("-", "_"), "side": side, "size": qty, "size_unit": unit,
                "contracts": abs(size),
                "entry_price": f(p.get("averagePrice")), "mark_price": f(p.get("markPrice")),
                "stop_loss": s.get("sl"), "take_profit": s.get("tp"),
                "liquidation_price": f(p.get("liquidationPrice")),
                "leverage": f(p.get("leverage")), "margin_mode": p.get("marginMode"),
                "unrealized_pnl": f(p.get("unrealizedPnl"), 0.0),
            })
        out_orders = []
        for o in orders:
            px = f(o.get("price"))
            if not px: continue
            mark = tickers.get(o["instId"])
            qty, unit = to_coins(f(o.get("size")), specs.get(o["instId"]))
            out_orders.append({
                "symbol": o["instId"].replace("-", "_"),
                "side": "long" if o["side"] == "buy" else "short",
                "order_type": o.get("orderType", "limit"), "limit_price": px,
                "size": qty, "size_unit": unit, "contracts": f(o.get("size")),
                "reduce_only": o.get("reduceOnly") == "true",
                "stop_loss": f(o.get("slTriggerPrice")), "take_profit": f(o.get("tpTriggerPrice")),
                "mark_price": mark, "distance_pct": pct_dist(px, mark),
            })
        det = bal.get("details", []) if isinstance(bal, dict) else bal
        equity = f(bal.get("totalEquity")) if isinstance(bal, dict) else None
        equity = equity if equity is not None else sum(f(d.get("equity"), 0) for d in det)
        avail = sum(f(d.get("available"), 0) for d in det if d.get("currency") in ("USDT", "USDC"))
        return {"id": "blofin", "name": "BloFin", "currency": "USDT", "equity": equity,
                "available_balance": avail, "unrealized_pnl": sum(p["unrealized_pnl"] for p in out_pos),
                "status": "ok", "error": None}, out_pos, out_orders


# ------------------------------------------------------------------- OKX
class OKX:
    """OKX v5 REST API. Perpetual swaps and dated futures only (instType SWAP/FUTURES).
    Use a read-only API key. Docs: https://www.okx.com/docs-v5/en/"""
    INST_TYPES = ("SWAP", "FUTURES")

    def __init__(self):
        self.key = os.getenv("OKX_API_KEY")
        self.secret = os.getenv("OKX_API_SECRET")
        self.pw = os.getenv("OKX_PASSPHRASE")
        self.base = os.getenv("OKX_BASE_URL", "https://www.okx.com")  # EEA: https://eea.okx.com, US: https://us.okx.com
        self.demo = os.getenv("OKX_DEMO", "").lower() in ("1", "true", "yes")

    def enabled(self):
        return all([self.key, self.secret, self.pw])

    def _get(self, path, params=None, private=True):
        qs = ("?" + "&".join(f"{k}={v}" for k, v in params.items())) if params else ""
        path += qs
        headers = {"x-simulated-trading": "1"} if self.demo else {}
        if private:
            ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            sig = hmac.new(self.secret.encode(), f"{ts}GET{path}".encode(), hashlib.sha256).digest()
            headers.update({"OK-ACCESS-KEY": self.key, "OK-ACCESS-SIGN": base64.b64encode(sig).decode(),
                            "OK-ACCESS-TIMESTAMP": ts, "OK-ACCESS-PASSPHRASE": self.pw})
        r = requests.get(self.base + path, headers=headers, timeout=TIMEOUT)
        r.raise_for_status()
        j = r.json()
        if j.get("code") not in ("0", 0):
            raise RuntimeError(f"OKX {path}: {j.get('code')} {j.get('msg')}")
        return j["data"]

    @staticmethod
    def sym(inst_id):  # BTC-USDT-SWAP -> BTC_USDT, BTC-USD-250328 -> BTC_USD_250328
        return inst_id.removesuffix("-SWAP").replace("-", "_")

    def fetch(self):
        bal = self._get("/api/v5/account/balance")[0]
        pos = [p for p in self._get("/api/v5/account/positions") if p.get("instType") in self.INST_TYPES]
        orders = [o for t in self.INST_TYPES for o in self._get("/api/v5/trade/orders-pending", {"instType": t})]
        algos = [o for t in self.INST_TYPES for k in ("conditional", "oco")
                 for o in self._get("/api/v5/trade/orders-algo-pending", {"instType": t, "ordType": k})]
        tickers = {t["instId"]: f(t.get("last")) for it in self.INST_TYPES
                   for t in self._get("/api/v5/market/tickers", {"instType": it}, private=False)}
        # OKX sizes are in contracts: ctVal x ctMult coins (linear) or USD (inverse) each
        specs = {i["instId"]: (i.get("ctType") or "linear", (f(i.get("ctVal")) or 0) * (f(i.get("ctMult")) or 1))
                 for it in self.INST_TYPES
                 for i in self._get("/api/v5/public/instruments", {"instType": it}, private=False)}

        # SL/TP per (instId, posSide): pending conditional/oco algos, overridden by
        # TP/SL attached to the position itself (closeOrderAlgo)
        sl_tp = {}
        for o in algos:
            d = sl_tp.setdefault((o["instId"], o.get("posSide", "net")), {})
            if f(o.get("slTriggerPx")): d["sl"] = f(o["slTriggerPx"])
            if f(o.get("tpTriggerPx")): d["tp"] = f(o["tpTriggerPx"])

        out_pos = []
        for p in pos:
            size = f(p.get("pos"), 0)
            if not size: continue
            ps = p.get("posSide", "net")
            side = ps if ps in ("long", "short") else ("long" if size > 0 else "short")
            s = dict(sl_tp.get((p["instId"], ps), {}))
            for a in p.get("closeOrderAlgo") or []:
                if f(a.get("slTriggerPx")): s["sl"] = f(a["slTriggerPx"])
                if f(a.get("tpTriggerPx")): s["tp"] = f(a["tpTriggerPx"])
            qty, unit = to_coins(abs(size), specs.get(p["instId"]), f(p.get("avgPx")))
            out_pos.append({
                "symbol": self.sym(p["instId"]), "side": side, "size": qty, "size_unit": unit,
                "contracts": abs(size), "entry_price": f(p.get("avgPx")), "mark_price": f(p.get("markPx")) or tickers.get(p["instId"]),
                "stop_loss": s.get("sl"), "take_profit": s.get("tp"),
                "liquidation_price": f(p.get("liqPx")),
                "leverage": f(p.get("lever")), "margin_mode": p.get("mgnMode"),
                "unrealized_pnl": f(p.get("upl"), 0.0),
            })
        out_orders = []
        for o in orders:
            px = f(o.get("px"))
            if not px: continue  # market orders have no price
            mark = tickers.get(o["instId"])
            qty, unit = to_coins(f(o.get("sz")), specs.get(o["instId"]), px)
            # TP/SL attached to the order (applied once it fills)
            att = (o.get("attachAlgoOrds") or [{}])[0]
            sl = f(att.get("slTriggerPx")) or f(o.get("slTriggerPx"))
            tp = f(att.get("tpTriggerPx")) or f(o.get("tpTriggerPx"))
            out_orders.append({
                "symbol": self.sym(o["instId"]),
                "side": "long" if o["side"] == "buy" else "short",
                "order_type": o.get("ordType", "limit"), "limit_price": px,
                "size": qty, "size_unit": unit, "contracts": f(o.get("sz")),
                "reduce_only": o.get("reduceOnly") == "true",
                "stop_loss": sl, "take_profit": tp,
                "mark_price": mark, "distance_pct": pct_dist(px, mark),
            })
        stables = [d for d in bal.get("details", []) if d.get("ccy") in ("USDT", "USDC", "USD")]
        avail = sum(f(d.get("availEq")) or f(d.get("availBal"), 0) for d in stables)
        return {"id": "okx", "name": "OKX", "currency": "USD", "equity": f(bal.get("totalEq"), 0.0),
                "available_balance": avail, "unrealized_pnl": sum(p["unrealized_pnl"] for p in out_pos),
                "status": "ok", "error": None}, out_pos, out_orders


# ----------------------------------------------------------- Hyperliquid
class Hyperliquid:
    def __init__(self):
        self.addr = os.getenv("HYPERLIQUID_ADDRESS")
        self.url = os.getenv("HYPERLIQUID_API_URL", "https://api.hyperliquid.xyz") + "/info"

    def enabled(self):
        return bool(self.addr) and self.addr != "0x..."

    def _post(self, body):
        r = requests.post(self.url, json=body, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()

    def fetch(self):
        st = self._post({"type": "clearinghouseState", "user": self.addr})
        orders = self._post({"type": "frontendOpenOrders", "user": self.addr})
        mids = {k: f(v) for k, v in self._post({"type": "allMids"}).items()}
        ms = st["marginSummary"]

        tpsl = {}
        for o in orders:
            if o.get("isTrigger") and o.get("reduceOnly"):
                t = f(o.get("triggerPx"))
                cond = o.get("orderType", "").lower()
                tpsl.setdefault(o["coin"], {})["sl" if "stop" in cond else "tp"] = t

        out_pos = []
        for ap in st["assetPositions"]:
            p = ap["position"]; szi = f(p["szi"], 0)
            if not szi: continue
            s = tpsl.get(p["coin"], {})
            out_pos.append({
                "symbol": f"{p['coin']}_USDC", "side": "long" if szi > 0 else "short", "size": abs(szi),
                "size_unit": "coin",
                "entry_price": f(p.get("entryPx")), "mark_price": mids.get(p["coin"]),
                "stop_loss": s.get("sl"), "take_profit": s.get("tp"),
                "liquidation_price": f(p.get("liquidationPx")),
                "leverage": f(p["leverage"]["value"]), "margin_mode": p["leverage"]["type"],
                "unrealized_pnl": f(p.get("unrealizedPnl"), 0.0)})
        out_orders = []
        for o in orders:
            if o.get("isTrigger") or o.get("reduceOnly"): continue
            px = f(o["limitPx"]); mark = mids.get(o["coin"])
            out_orders.append({
                "symbol": f"{o['coin']}_USDC", "side": "long" if o["side"] == "B" else "short",
                "order_type": o.get("orderType", "Limit"), "limit_price": px, "size": f(o["sz"]),
                "size_unit": "coin", "reduce_only": False, "stop_loss": None, "take_profit": None, "mark_price": mark, "distance_pct": pct_dist(px, mark)})
        return {"id": "hyperliquid", "name": "Hyperliquid", "currency": "USDC",
                "equity": f(ms["accountValue"], 0.0), "available_balance": f(st.get("withdrawable"), 0.0),
                "unrealized_pnl": sum(p["unrealized_pnl"] for p in out_pos),
                "status": "ok", "error": None}, out_pos, out_orders


# ------------------------------------------------------------------ GMGN
class GMGN:
    """GMGN has no documented public perps API. Reads a manual JSON file
    containing {"account": {...}, "positions": [...], "limit_orders": [...]}
    in the same shape as data.json. Replace fetch() when an API is available."""
    def __init__(self):
        self.path = os.getenv("GMGN_MANUAL_FILE")

    def enabled(self):
        return bool(self.path) and os.path.exists(self.path)

    def fetch(self):
        d = json.load(open(self.path))
        acc = {"id": "gmgn", "name": "GMGN", "currency": "USDC", "status": "ok", "error": None,
               "equity": 0, "available_balance": 0, "unrealized_pnl": 0, **d.get("account", {})}
        return acc, d.get("positions", []), d.get("limit_orders", [])


# ------------------------------------------------------------------ main
SOURCES = (BloFin, OKX, Hyperliquid, GMGN)


def configured():
    """Names of the sources that have credentials in the environment."""
    return [cls.__name__ for cls in SOURCES if cls().enabled()]


def build():
    accounts, positions, orders = [], [], []
    for cls in SOURCES:
        src = cls(); name = cls.__name__.lower()
        if not src.enabled():
            print(f"[skip] {name}: not configured", file=sys.stderr); continue
        try:
            acc, pos, ords = src.fetch()
        except Exception as e:
            print(f"[error] {name}: {e}", file=sys.stderr)
            accounts.append({"id": name, "name": cls.__name__, "currency": "USD", "equity": 0,
                             "available_balance": 0, "unrealized_pnl": 0, "status": "error", "error": str(e)})
            continue
        for x in pos + ords: x["exchange"] = acc["id"]
        accounts.append(acc); positions += pos; orders += ords
    orders.sort(key=lambda o: (o.get("distance_pct") is None, o.get("distance_pct") or 0))
    return {"schema_version": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "totals": {"equity": sum(a["equity"] for a in accounts),
                       "unrealized_pnl": sum(a["unrealized_pnl"] for a in accounts),
                       "open_positions": len(positions), "pending_orders": len(orders)},
            "accounts": accounts, "positions": positions, "limit_orders": orders}


def write(path):
    data = build(); tmp = path + ".tmp"
    json.dump(data, open(tmp, "w"), indent=2); os.replace(tmp, path)  # atomic
    print(f"wrote {path}: {data['totals']}")


if __name__ == "__main__":
    out = os.getenv("OUTPUT_FILE", "data/data.json")
    out = out if os.path.isabs(out) else str(ROOT / out)
    if "--loop" in sys.argv:
        while True:
            write(out); time.sleep(int(os.getenv("REFRESH_SECONDS", 15)))
    else:
        write(out)
