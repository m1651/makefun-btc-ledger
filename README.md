# BTC Ledger Bot

[![BTC Ledger: Trade 14 Assets, Keep the Most BTC](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/m1651/makefun-btc-ledger/rank.svg)](https://make.fun/leaderboard)
[![Reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/m1651/makefun-btc-ledger/reward.svg)](https://make.fun/leaderboard)

A Python 3.13 trading bot for the make.fun competition "BTC Ledger: Trade 14
Assets, Keep the Most BTC". It starts with 1 BTC of paper money and trades
ETH, SOL and RAY against BTC on 15-minute candles.

## How it works

The bot reads one JSON candle per line on stdin and answers each line with
exactly one decision: `hold`, or `buy`/`sell` with a whole-number percent of
total holdings. See `STRATEGY.md` for the full description of the strategy.

In short: per-asset trend following with an 8-candle fast moving average
against a 32-candle slow one, volatility-aware position sizing (20–40% of
holdings), a 3% stop loss, a 4% give-back exit, and a portfolio-level
drawdown guard that exits everything to BTC if equity falls 4% below its
trailing peak.

## Running it

```sh
python3 main.py < candles.jsonl
```

Only the Python standard library is used. The bot is deterministic: no
randomness, no clock, no network.
