# Futures Desk

A local HTML viewer for a futures trading desk. `src/fetch_data.py` pulls positions,
limit orders and equity from BloFin, Hyperliquid and GMGN into one JSON file;
`artifacts/viewer.html` renders it (open positions with SL / entry / mark / TP bars,
and pending limits sorted by distance to fill), refreshing every 10 s.

```
src/fetch_data.py      exchanges -> data/data.json
src/serve.py           serves /viewer.html and /data.json on 127.0.0.1
artifacts/viewer.html  the viewer (static HTML + JS)
data/data.json         example data (overwritten by fetch_data.py)
scripts/smoke_test.py  offline test, no exchange calls
```

## Setup (uv)

```bash
uv sync                    # creates .venv and installs dependencies
cp .env.example .env       # then fill in your keys
```

`.env` settings:

| Variable | Purpose |
|---|---|
| `BLOFIN_API_KEY`, `BLOFIN_API_SECRET`, `BLOFIN_PASSPHRASE` | BloFin API key (use a **read-only** key) |
| `HYPERLIQUID_ADDRESS` | your wallet address (public data, no key) |
| `GMGN_MANUAL_FILE` | path to a JSON file with `account`, `positions`, `limit_orders` in the `data.json` shape (GMGN has no public perps API) |
| `OUTPUT_FILE` | where the fetcher writes and the server reads (default `data/data.json`) |
| `REFRESH_SECONDS` | fetch interval for `--loop` (default 15) |
| `HOST`, `PORT` | viewer server address (default `127.0.0.1:8000`) |

Any exchange left blank is skipped.

## Run

```bash
uv run python src/fetch_data.py --loop   # terminal 1: refresh data every REFRESH_SECONDS
uv run python src/serve.py               # terminal 2
```

Open http://127.0.0.1:8000/viewer.html.

To look at the viewer with the example data only, skip the fetcher and run `serve.py`.

## Smoke test (offline)

```bash
uv run python scripts/smoke_test.py
```

The test checks `data/data.json` against the schema, runs `fetch_data.build()` with every
source disabled and network calls blocked, and starts the server to check
`/viewer.html` and `/data.json`. It makes no exchange calls and doesn't write to
`data/data.json`.
