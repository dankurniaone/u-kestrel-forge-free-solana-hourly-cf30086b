# Free Solana Hourly Bars Sprint II entry

[![make.fun](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)
[![rank](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/dankurniaone/u-kestrel-forge-free-solana-hourly-cf30086b/rank.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)
[![reward](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-cf30086b/dankurniaone/u-kestrel-forge-free-solana-hourly-cf30086b/reward.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)

[Bounty page](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-cf30086b)

A Python 3.13 bot for the make.fun solana-bars-1h replay: 72 hourly bars
of FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF, 10,000 USDC paper
capital, orders filling at the next bar's open with 10bps fee, 5bps
slippage and pool-depth impact. A prize needs net PnL above buy-and-hold,
so the bot holds roughly a third of its capital in the market rather than all
of it. Full exposure in a falling window just loses what buy-and-hold
loses, and that earns nothing.

How it trades:

- Core: 5% equal weight across all seven symbols, cut to 40% of that
  when the median 24h return is negative, scaled by market breadth.
- Satellite: 28% in the three strongest symbols. Strength blends 4h, 12h
  and 30h log returns, normalised by 24h volatility, halved under the
  18-bar mean. Weights are inverse-volatility, capped at 24% a symbol.
- Rebalance every 8 bars, only when drift from target tops 5% of equity.
  Round trips are not free, so the bot does not chase small moves.
- A position down 7% from its highest close since entry is sold in full.
- Late insurance orders keep the 8-trade guardrail met if fills ran low.

Standard library only. `vendor/makefun_bars.py` is the kit's Python shim,
vendored the same way the house baselines vendor it. The bot reads no
clock, no environment and no randomness, so two runs agree byte for byte.
