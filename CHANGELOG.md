# Changelog

All notable changes to Futures Desk are listed here, newest first.

## [v0.3] - 2026-12-20

### Changed
- **Viewer redesign**: clear layout with separate panels: a header (exchange filter, last
  updated, refresh, settings, *Save snapshot*), a status banner, four summary cards, an
  *Equity allocation* bar, and *Open positions* / *Pending orders* tables with column headings.
- Data source, *Fetch now*, *Auto* and the interval moved into a **settings menu** (gear
  icon) in the header, together with the fetch status line.
- The four summary cards (*Total equity*, *Available balance*, *Unrealized PnL*,
  *Gross risk at SL*) always stay on one row; on phones the amounts are shortened
  (e.g. `$25.8K`).
- **Responsive layout**: on tablets and phones the tables become compact cards with labels.
- Price-range bar now labels SL, entry, mark and TP, and works when only SL or only TP is set.

### Added
- **Risk % toggle** *Portfolio | Per exchange*: loss at SL as % of the whole portfolio or of
  the position's own exchange, for open positions and for pending orders if filled.
- "Gross risk at SL" card with the total and the extra risk from pending orders with an SL.
- Contract sizes on BloFin and OKX are converted to coins (using each instrument's contract
  value), so the risk figures are correct.
- SL / TP attached to pending orders are read from BloFin and OKX.
- **Stop-loss labels**: *No SL* and *Risk-free* on positions; *SL &lt;price&gt;*, *No SL* or
  *Reduce-only* on pending orders, with the risk if filled under the label.
- Warnings in the panel headers, e.g. "4 pending orders without SL".
- **Sort by** on both panels (risk, PnL, closest to fill, symbol, exchange), remembered by
  the browser.
- **Equity allocation** bar showing each exchange's share of total equity.
- A banner that says when you are not looking at fresh live data (sample or snapshot
  selected, no exchange configured, server unreachable, last fetch failed).
- **Coin icons** next to each pair: 50 SVGs in `assets/icons/` (top 50 coins by market cap that
  [spothq/cryptocurrency-icons](https://github.com/spothq/cryptocurrency-icons) has, CC0),
  served at `/icons/<symbol>.svg`; a coloured letter circle for coins without one.
- Icons for PYTH, ENA, ENS, BOME, WLD, MON (Monad; `MONAD…` pairs too), ARB, ZRO
  (SVG, from Hyperliquid) and BASED, ICNT, EVAA, AKE (PNG, from CoinGecko). PNG icons are
  now supported.
- A screenshot of the viewer in the README (`assets/viewer.png`).
- This changelog.

### Fixed
- `.gitignore` now ignores everything in `data/` (live file and snapshots), not only
  `data/*.json` at the top level.

## [v0.2-beta] - 2026-12-20

### Added
- **Fetch from the UI, no second terminal**: `serve.py` runs `fetch_data.py` itself.
  *Fetch now* runs it once; *Auto* + interval runs it on a timer (`AUTO_FETCH`,
  `REFRESH_SECONDS`).
- The server refuses to fetch when no exchange is configured, so `data.json` is never
  overwritten with empty data.
- README: requirements "for dummies" (Python 3.11+, uv) and a setup option with plain
  `pip` and `requirements.txt`.

## [v0.1-beta] - 2026-12-20

First release.

### Added
- HTML viewer (`artifacts/viewer.html`) for open positions and limit orders, served by
  `src/serve.py`.
- `src/fetch_data.py` for BloFin, OKX, Hyperliquid and a manual GMGN file, writing
  `data/data.json`.
- Data source dropdown (live, sample, saved snapshots) and a *Save snapshot* button
  (timestamped files in `data/snapshots/`).
- `pyproject.toml` + `uv.lock` for uv, `.env.example` for keys and settings.
- Offline smoke test (`scripts/smoke_test.py`) with sample data in `assets/sample.json`.
- `docs/discord-integration.md`: proposal for a hosted Discord bot and a Discord Activity.

[Unreleased]: https://github.com/i-mein/trading-desk-ui/compare/v0.2-beta...HEAD
[v0.2-beta]: https://github.com/i-mein/trading-desk-ui/compare/v0.1-beta...v0.2-beta
[v0.1-beta]: https://github.com/i-mein/trading-desk-ui/releases/tag/v0.1-beta
