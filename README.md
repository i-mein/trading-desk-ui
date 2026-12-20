# Futures Trading Desk

A local HTML viewer for a futures trading desk. `src/fetch_data.py` pulls positions, limit orders and equity from supported exchanges (BloFin, OKX, Hyperliquid, etc.) into one JSON file;
`artifacts/viewer.html` renders it (open positions with SL / entry / mark / TP bars, and pending limits sorted by distance to fill), refreshing every 10 s.

```
src/fetch_data.py      exchanges -> data/data.json
src/serve.py           serves the viewer + data, snapshot and fetch endpoints on 127.0.0.1
artifacts/viewer.html  the viewer (static HTML + JS)
assets/sample.json     example data (committed, never overwritten)
data/                  your private data, git-ignored:
  data.json            live data (overwritten by fetch_data.py)
  snapshots/           saved snapshots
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
| `OKX_API_KEY`, `OKX_API_SECRET`, `OKX_PASSPHRASE` | OKX v5 API key, **Read** permission only (SWAP + FUTURES positions, limits, TP/SL) |
| `OKX_BASE_URL` | `https://www.okx.com` (default); EEA accounts `https://eea.okx.com`, US `https://us.okx.com` |
| `OKX_DEMO` | `1` to read an OKX demo-trading account |
| `HYPERLIQUID_ADDRESS` | your wallet address (public data, no key) |
| `GMGN_MANUAL_FILE` | path to a JSON file with `account`, `positions`, `limit_orders` in the `data.json` shape (GMGN has no public perps API) |
| `OUTPUT_FILE` | where the fetcher writes and the server reads (default `data/data.json`) |
| `REFRESH_SECONDS` | fetch interval for `--loop` (default 15) |
| `HOST`, `PORT` | viewer server address (default `127.0.0.1:8000`) |
| `SNAPSHOT_DIR` | where **Save snapshot** writes (default `data/snapshots`) |
| `FETCH_TIMEOUT` | seconds before **Fetch now** gives up (default 120) |

Any exchange left blank is skipped. OKX position sizes are in contracts, not coins.

## Run

```bash
uv run python src/fetch_data.py --loop   # terminal 1: refresh data every REFRESH_SECONDS
uv run python src/serve.py               # terminal 2
```

Open http://127.0.0.1:8000/viewer.html.

## Viewer controls

- **Source** dropdown: *Live* (`data.json`, re-read every 10 s), *Sample* (`sample.json`)
  or any saved snapshot, newest first.
- **Exchange** dropdown: filter by account.
- **Refresh**: reload the selected source and the list of snapshots.
- **Fetch now**: runs `src/fetch_data.py` once on the server, then shows the live data.
  Exchanges that are skipped or fail are listed under the header. Exchanges with no
  keys in `.env` are skipped, so with an empty `.env` this writes an **empty**
  `data.json`.
- **Save snapshot**: copies the selected source to
  `data/snapshots/snapshot_YYYYMMDDTHHMMSSZ.json` (UTC) and adds it to the Source list.

To look at the example data only, run `serve.py` and pick *Sample*.

Server endpoints (local only): `GET /sources`, `GET /data.json?source=live|sample|snapshot:<file>`,
`POST /snapshot?source=<id>`, `POST /fetch`.

## Smoke test (offline)

```bash
uv run python scripts/smoke_test.py
```

The test checks `data/sample.json` against the schema and runs `fetch_data.build()` with
every source disabled and network calls blocked. It then starts the server on a temporary
live file and snapshot folder, and checks the viewer, the sources list, snapshots,
**Fetch now** and that bad paths return 404. It makes no exchange calls and doesn't
touch `data/`. Set `SMOKE_DEBUG=1` to see the server log.

## Docs

- [Discord integration: hosted bot and Discord Activity](docs/discord-integration.md)
