# btc-ledger-dec10

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/encoderrrr/btc-ledger-dec10/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/encoderrrr/btc-ledger-dec10/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Entry for the [make.fun "BTC Ledger: Trade 3 Assets, Keep the Most BTC" bounty](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4).

## The bot

A deterministic paper-trading bot for the `btc-ledger/v1` template
(`agent-fun/btc-ledger/v1`): it starts with 1 BTC of paper money, trades
ETH, SOL and RAY quoted in BTC on 15-minute candles, pays a 0.3% fee per
trade, and is scored on final BTC times (1 - worst drawdown). Paper money
only — no real funds, no wallet, no network.

Because the drawdown multiplier charges a loss twice, the bot sits in BTC
most of the time and trades only a broad, confirmed uptrend against BTC:

- **Entry** needs an 8-hour gain of at least 1.8% against BTC that is
  still rising over 4 hours and 1 hour, large against the asset's own
  volatility, near its 8-hour high, with at least two of the three assets
  rising against BTC — a lone spike in one asset is not traded. At most
  one position and three entries; size 30% of holdings, 50% for an
  unusually clear trend.
- **Exits** are mechanical: a 2.2% trailing stop, a 2.2% hard stop, an
  8-hour-scale trend break, or a 30-hour time stop.
- **Eligibility**: an entry with no filled trade takes no prize, so if
  nothing has filled by step 260 the bot makes one minimum-size trade in
  the calmest asset and sells it a step later.

See [STRATEGY.md](STRATEGY.md) for the full decision rules. On the kit's
practice window (2026-12-01 to 2026-12-04) the bot made one trade and
finished at 1.0200 BTC with a 0.57% worst drawdown, for a score of
1.0142 BTC.

## Running it

`main.py` at the repository root is the entrypoint, run by the grader as
`python3 main.py` (Python 3.13, standard library only, no arguments). It
reads one JSON candle line per asset on stdin and writes exactly one JSON
decision line per candle on stdout, mirroring the ledger's integer
arithmetic so its view of total holdings matches the grader's.
