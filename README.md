# Futures Trading Desk

A local HTML viewer for a futures trading desk. `src/fetch_data.py` pulls positions, limit orders and equity from supported exchanges (BloFin, OKX, Hyperliquid, etc.) into one JSON file; `artifacts/viewer.html` renders it (open positions with SL / entry / mark / TP bars, and pending limits sorted by distance to fill), refreshing every 10 s.

![Futures Desk viewer showing the sample data: account cards, open positions with risk and SL / entry / TP bars, and limits closest to fill](assets/viewer.png)

*The viewer with the built-in sample data (`assets/sample.json`), risk shown as % of the whole portfolio.*

```
src/fetch_data.py      exchanges -> data/data.json
src/serve.py           serves the viewer + data, snapshot and fetch endpoints on 127.0.0.1
artifacts/viewer.html  the viewer (static HTML + JS)
assets/sample.json     example data (committed, never overwritten)
assets/icons/          coin icons (62 coins, SVG/PNG), shown next to each pair
data/                  your private data, git-ignored:
  data.json            live data (overwritten by fetch_data.py)
  snapshots/           saved snapshots
scripts/smoke_test.py  offline test, no exchange calls
```

## Requirements

| You need | Version | Check with | Get it |
|---|---|---|---|
| **Python** | **3.11 or newer** | `python3 --version` (Windows: `py --version`) | [python.org/downloads](https://www.python.org/downloads/), or `brew install python@3.13` on macOS. With uv you can skip this: uv downloads a matching Python itself. |
| **uv** (recommended) | any recent | `uv --version` | macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh \| sh` · Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` · or `brew install uv` · or `pip install uv`. See [docs.astral.sh/uv](https://docs.astral.sh/uv/getting-started/installation/). |
| **pip** (only without uv) | comes with Python | `python3 -m pip --version` | Included with Python from python.org |
| **A web browser** | any modern one | | Chrome, Firefox, Safari, Edge |
| **Exchange API keys** | **read-only** | | Create them in each exchange's API settings. Never give the keys trade or withdraw permission. |

You also need a terminal: *Terminal* on macOS, *PowerShell* on Windows. All commands below are run from the project folder (the one containing this README):

```bash
cd path/to/trading-desk-ui
```

## Setup

### Option A: with uv  

```bash
uv sync                    # creates .venv (downloads Python 3.11+ if needed) and installs dependencies
cp .env.example .env       # Windows: copy .env.example .env
```

### Option B: without uv  

```bash
python3 -m venv .venv                  # Windows: py -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                   # Windows: copy .env.example .env
```

After activating, your prompt starts with `(.venv)`. Activate it again each time you open a new terminal; `python` then means the project's Python. Skipping the virtual environment and installing into your system Python also works, but isn't recommended.

### Then: add your keys

Open `.env` in any text editor and fill in the exchanges you use. Leave the others
blank. `.env` is git-ignored, so your keys are never committed.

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
| `REFRESH_SECONDS` | auto-fetch interval in seconds, 5–3600 (default 15); also used by `fetch_data.py --loop` |
| `AUTO_FETCH` | `1` (default): the server starts fetching on its own when an exchange is configured; `0`: start with auto-fetch off |
| `HOST`, `PORT` | viewer server address (default `127.0.0.1:8000`) |
| `SNAPSHOT_DIR` | where **Save snapshot** writes (default `data/snapshots`) |
| `FETCH_TIMEOUT` | seconds before **Fetch now** gives up (default 120) |

Any exchange left blank is skipped. OKX position sizes are in contracts, not coins.

## Run

```bash
uv run python src/serve.py      # Option A (uv)
python src/serve.py             # Option B (pip), with .venv activated
```

Open http://127.0.0.1:8000/viewer.html. The server runs `fetch_data.py` itself every `REFRESH_SECONDS`, so there is nothing else to start. The fetcher still works on its own
(`uv run python src/fetch_data.py`, or `python src/fetch_data.py` with pip; add `--loop` to keep it running) if you want data without the viewer.

Stop the server with **Ctrl+C** in its terminal.

`.env` is read when the server starts: restart it after adding or changing keys.

## Viewer controls

- **Exchange** dropdown (header): filter by account.
- **Refresh** (↻ icon): reload the selected source and the list of snapshots.
- **Settings** (⚙ icon) opens a small menu with:
  - **Data source**: *Live* (`data.json`, re-read every 10 s), *Sample* (`assets/sample.json`)
    or any saved snapshot, newest first.
  - **Fetch now**: runs `src/fetch_data.py` once, then shows the live data. Exchanges
    that are skipped or fail are listed under the header.
  - **Auto every** + interval: turn the server's auto-fetch on or off and pick how often it
    runs (15 s – 5 min). The status line at the bottom of the menu shows the configured
    exchanges, the next run and the result of the last fetch. A change lasts until the
    server restarts; set defaults with `AUTO_FETCH` and `REFRESH_SECONDS`.
- A yellow banner says when you are not looking at fresh live data (sample or snapshot
  selected, no exchange configured, server unreachable); it turns red when the last
  fetch or an exchange failed.
- With no exchange configured in `.env`, **Fetch now** and **Auto** are disabled, so
  `data.json` is never overwritten with empty data.
- **Sort by** on each panel: positions by risk, PnL, symbol or exchange; orders by
  closest to fill, risk if filled, symbol or exchange (remembered by the browser).
- **Coin icons** next to each pair, from [`assets/icons/`](assets/icons/README.md); coins
  without an icon get a letter circle. To add one, drop `<symbol>.svg` or `.png` (lower case) in that folder.
- **SL labels**: positions show *No SL* or *Risk-free*; pending orders show *SL &lt;price&gt;*,
  *No SL* or *Reduce-only*, and the panel header counts orders without an SL.
- The layout adapts to tablet and phone widths; the four summary cards always stay on one
  row (amounts shorten to e.g. `$25.8K` on phones).
- **Portfolio | Per exchange** toggle (on the Open positions panel, remembered by the
  browser): what the risk percentages are measured against: the equity of all accounts
  together, or the equity of the exchange the position is on.
- **Save snapshot** (header): copies the selected source to
  `data/snapshots/snapshot_YYYYMMDDTHHMMSSZ.json` (UTC) and adds it to the Data source list.

To look at the example data only, run `serve.py` and pick *Sample*.

### What the numbers mean

| Where | Number | Meaning |
|---|---|---|
| Open positions | **Risk** | Loss if the stop loss is hit, from your entry: `size × \|entry − SL\|`. *Risk-free* when the SL is already past entry in profit; *No SL* when none is set. |
| Closest to fill | **% to fill** | How far the price must move to reach your limit: `\|limit − price\| / price`. Not related to your balance. |
| Closest to fill | **Risk** | Loss if the order fills and its attached SL is hit. Without an SL, the order's size as a % of balance. Reduce-only orders add no risk. |
| Cards | **Risk at SL** | Sum of all open positions' risk (positions without SL are not counted and are flagged), plus the extra risk if all limits that have an SL fill. |

USDT, USDC and USD balances are treated as equal. BloFin and OKX report sizes in
contracts; the fetcher converts them to coins using each market's contract size. If a
market's contract size is unknown, the position shows "risk n/a". Order SLs are read
from BloFin and OKX (TP/SL attached to the order); Hyperliquid orders show size only.

Server endpoints (local only): 
- `GET /sources`
- `GET /data.json?source=live|sample|snapshot:<file>`
- `POST /snapshot?source=<id>`
- `POST /fetch`, `GET /status` 
- `POST /auto?enabled=0|1&interval=<s>`
- `GET /icons` (list), `GET /icons/<symbol>.svg|png`

## Smoke test (offline)

```bash
uv run python scripts/smoke_test.py    # Option A (uv)
python scripts/smoke_test.py           # Option B (pip), with .venv activated
```

The test checks `assets/sample.json` against the schema and runs `fetch_data.build()` with every source disabled and network calls blocked. It then starts the server on a temporary live file and snapshot folder, and checks the viewer, the sources list, snapshots, **Fetch now**, auto-fetch (using a local GMGN file, so no network) and that bad paths return 404. It makes no exchange calls and doesn't
touch `data/`. Set `SMOKE_DEBUG=1` to see the server log.

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for what changed in each release.
