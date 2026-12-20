# Coin icons

`src/serve.py` serves these at `/icons/<file>`, and the viewer shows them next to each pair.
Coins without a file here get a coloured circle with their first letter.

## Where they come from

| Icons | Source | License |
|---|---|---|
| 50 SVGs: the top 50 coins by market cap (CoinGecko, December 2026) that the set has | [spothq/cryptocurrency-icons](https://github.com/spothq/cryptocurrency-icons) | CC0 1.0 (public domain) |
| `pyth` `ena` `ens` `bome` `wld` `mon` `arb` `zro` (SVG) | Hyperliquid's coin icons (`app.hyperliquid.xyz/coins/<COIN>.svg`) | project logos |
| `based` `icnt` `evaa` `ake` (PNG, 250×250) | CoinGecko coin images | project logos |

The logos belong to their projects; they are used here only to label each coin.

- `mon` is Monad: pairs named `MON…` or `MONAD…` both use it (alias in `artifacts/viewer.html`).
- `based` is *Based* (CoinGecko id `based-one`), `icnt` Impossible Cloud Network, `evaa`
  EVAA Protocol, `ake` Akedo. Other tokens use some of these tickers too.
- `SKY` and `BEAM` from the spothq set were left out on purpose: those icons are for the old
  Skycoin and the old Beam privacy coin, not today's tokens.

## Add a coin

Save its icon as `<symbol>.svg` or `<symbol>.png` in lower case (e.g. `sui.svg`), letters and
digits only, then reload the page. Hyperliquid (`https://app.hyperliquid.xyz/coins/SUI.svg`)
and CoinGecko are good sources. Use only files you trust: check that an SVG has no
`<script>`, `on…=` handlers or links to other sites.

Still without an icon (from the top 150 by market cap): HYPE, SUI, NEAR, HBAR, SHIB, PEPE,
TON, ONDO and others.
