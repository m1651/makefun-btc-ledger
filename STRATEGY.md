# Strategy

This bot trades ETH, SOL and RAY against BTC on 15-minute candles, starting
from 1 BTC of paper money. It is a trend follower with a safety net, not a
high-frequency trader: every round trip costs 0.6% in fees, so it only trades
when the signal is clear and then lets the position run.

## Trend signal

For each asset separately I keep the log of the close price and compare two
moving averages of it: a fast one over the last 8 candles (2 hours) and a slow
one over the last 32 candles (8 hours). When the fast average sits above the
slow one, the asset has been rising against BTC over the last few hours and I
consider it in an uptrend; when it falls back below, the uptrend is over.

## Entries

When an asset is in an uptrend and I hold none of it, I buy. The buy is
20–40% of my total holdings, sized by how jumpy the asset has been lately:
if the standard deviation of its recent 15-minute log returns is high I buy
only 20%, if it is calm I buy 40%, otherwise 30%. The size is capped by the
BTC cash I actually hold, so a buy is never rejected for lack of funds. After
selling an asset I wait 4 candles before buying it again, to avoid whipsawing
in and out on a choppy sideways market. I stop opening new positions in the
last ~7 hours of the window, since a late entry has little time to pay back
its fee.

Because the entry must make at least one trade, there is a fallback: if no
trade has filled yet after the first 24 candles and an asset has risen at
least 0.5% over the last 8 candles, I take a modest position on it even
though the full trend signal has not confirmed yet.

## Exits

I sell the whole position when any of these is true:

- the fast average drops back below the slow average (trend over);
- the price falls 3% below the price I bought at (stop loss);
- the price falls 4% below the highest close since I bought (give back the
  gains rather than ride a reversal down).

## Drawdown guard

I keep my own estimate of total holdings (BTC cash plus every position marked
at its latest close) and remember its trailing peak. If equity falls more
than 4% below that peak, I sell every position and sit in BTC until the trend
signal says it is safe to re-enter. This is what keeps the worst drawdown —
half of the score — shallow.

## Bookkeeping

The replay sends no balance feed, so I track cash and quantities myself in
the same integer units the rules use. An order decided on one line fills at
the next candle's open for that asset, so a pending order is settled when the
next line for that asset arrives exactly one step later; if the asset skips a
step the order was rejected and nothing changed. The bot is fully
deterministic: no randomness, no clock, no network, so the same candles
always produce the same decisions.
