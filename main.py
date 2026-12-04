#!/usr/bin/env python3
"""BTC Ledger bot: per-asset trend following on 15-minute candles quoted in BTC.

Strategy in one paragraph: for each of ETH, SOL and RAY I keep the log of the
close price and compare a fast moving average (8 candles, 2 hours) with a slow
one (32 candles, 8 hours). When the fast average is above the slow one the
asset is in an uptrend against BTC and I buy; when it drops back below, or the
price falls a few percent under where I entered, I sell the whole position.
Position size is 20-40% of total holdings, smaller when the asset has been
jumpy lately. A portfolio-level guard watches my estimated equity: if it falls
more than 4% below its trailing peak I sell everything and sit in BTC until
the trend re-establishes. To make sure the bot never ends the window without
trading, once enough candles have passed it will take a modest position on the
first asset showing even a mild up-move. No randomness, no network, no clock:
the same candles always give the same answers.

Bookkeeping, because the replay sends no balance feed: I track my own BTC
cash and each position's quantity, in the same integer units the rules use.
An order decided on one line fills at the next candle's open for that asset,
so a pending order is settled when the next line for that asset arrives
exactly one step later; if the asset skips a step, the order was rejected and
nothing changed. Buys spend a percent of estimated total holdings (cash plus
positions marked at their latest close) and are capped by the cash I actually
hold, so a buy is never rejected for insufficient BTC.
"""

import json
import math
import sys

STEP_MS = 15 * 60_000
START_PBTC = 1_000_000_000_000  # 1 BTC in pBTC
SCALE = 1_000_000_000_000       # price and quantity scale (10^-12)
FEE_NUM = 9970                  # 0.3% fee: keep 9970/10000
FEE_DEN = 10000

FAST_N = 8        # fast moving average, in candles
SLOW_N = 32       # slow moving average, in candles
VOL_N = 16        # candles used to judge recent jumpiness
BUY_BASE = 30     # base buy size, percent of total holdings
BUY_MIN = 20      # smallest buy the rules allow
BUY_MAX = 40      # largest single buy
ENTRY_MARGIN = 0.0   # fast average must beat slow by this much (log) to enter
STOP_PCT = 0.03   # sell if the price falls 3% below the entry price
PEAK_GIVEBACK = 0.04  # sell if the price falls 4% below its peak since entry
DD_GUARD = 0.04   # sell everything if equity falls 4% below its trailing peak
COOLDOWN = 4      # steps to wait before re-entering an asset after selling it
EARLY_AFTER = 24  # steps before the guaranteed-early-entry rule may fire
EARLY_MOVE = 0.005  # mild up-move (0.5% over FAST_N candles) that triggers it
NO_NEW_AFTER = 260  # do not open new positions in the last ~7 hours
HOLD = {"action": "hold"}


class AssetState:
    __slots__ = ("closes", "qty", "pending", "entry_price", "peak_price",
                 "last_sell_step", "steps")

    def __init__(self):
        self.closes = []        # log(close) per candle, oldest first
        self.qty = 0            # units held, in 10^-12 units
        self.pending = None     # (side, t) of an order waiting to fill
        self.entry_price = 0    # close (pBTC int) at the candle I bought on
        self.peak_price = 0     # highest close seen while holding
        self.last_sell_step = -10 ** 9
        self.steps = 0          # candles seen for this asset


class Bot:
    def __init__(self):
        self.cash = START_PBTC
        self.assets = {}
        self.peak_equity = START_PBTC
        self.lines_seen = 0
        self.traded_once = False

    # -- ledger helpers -------------------------------------------------
    def equity(self, closes):
        """Estimated total holdings in pBTC: cash plus positions at latest close."""
        total = self.cash
        for name, st in self.assets.items():
            if st.qty and name in closes:
                total += st.qty * closes[name] // SCALE
        return total

    def settle_pending(self, name, t, open_price):
        """Settle a pending order for this asset if this candle is the next step."""
        st = self.assets[name]
        pend = st.pending
        st.pending = None
        if pend is None or t != pend[1] + STEP_MS:
            return  # rejected (no candle next step) or nothing pending
        side = pend[0]
        if side == "buy":
            spend = pend[2]
            if spend > self.cash or open_price <= 0:
                return
            net = spend * FEE_NUM // FEE_DEN
            qty = net * SCALE // open_price
            if qty <= 0:
                return
            self.cash -= spend
            st.qty += qty
            st.entry_price = pend[3]
            st.peak_price = pend[3]
            self.traded_once = True
        else:  # sell
            qty = pend[2]
            if qty <= 0 or qty > st.qty:
                qty = st.qty
            if qty <= 0:
                return
            proceeds = qty * open_price // SCALE
            proceeds = proceeds * FEE_NUM // FEE_DEN
            self.cash += proceeds
            st.qty -= qty
            if st.qty == 0:
                st.entry_price = 0
                st.peak_price = 0
            self.traded_once = True

    # -- signal helpers -------------------------------------------------
    @staticmethod
    def _ma(values, n):
        if len(values) < n:
            return None
        return sum(values[-n:]) / n

    @staticmethod
    def _volatility(values):
        """Standard deviation of per-candle log returns over the last VOL_N."""
        if len(values) < VOL_N + 1:
            return 0.0
        rets = [values[i] - values[i - 1] for i in range(len(values) - VOL_N, len(values))]
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / len(rets)
        return math.sqrt(var)

    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset = c.get("asset")
        t = c.get("t")
        open_s = c.get("open")
        close_s = c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20:
            return HOLD
        close = int(close_s)
        if close <= 0:
            return HOLD

        self.lines_seen += 1
        st = self.assets.setdefault(asset, AssetState())
        # Settle any pending order for this asset at this candle's open.
        self.settle_pending(asset, t, int(open_s))

        st.closes.append(math.log(close))
        st.steps += 1
        if st.qty:
            st.peak_price = max(st.peak_price, close)

        closes_now = self._latest_closes()
        eq = self.equity(closes_now)
        if eq > self.peak_equity:
            self.peak_equity = eq

        fast = self._ma(st.closes, FAST_N)
        slow = self._ma(st.closes, SLOW_N)
        if fast is None or slow is None:
            return HOLD
        vol = self._volatility(st.closes)
        trend_up = fast > slow + ENTRY_MARGIN
        trend_dn = fast < slow

        # --- portfolio drawdown guard: exit everything to BTC -----------
        if eq < self.peak_equity * (1.0 - DD_GUARD) and st.qty:
            st.pending = ("sell", t, st.qty)
            st.last_sell_step = st.steps
            return {"action": "sell", "pct": 100}

        # --- exits -------------------------------------------------------
        if st.qty:
            fell_from_entry = close < st.entry_price * (1.0 - STOP_PCT)
            fell_from_peak = close < st.peak_price * (1.0 - PEAK_GIVEBACK)
            if trend_dn or fell_from_entry or fell_from_peak:
                st.pending = ("sell", t, st.qty)
                st.last_sell_step = st.steps
                return {"action": "sell", "pct": 100}
            return HOLD

        # --- entries -----------------------------------------------------
        if self.step_count() >= NO_NEW_AFTER:
            return HOLD
        if st.steps - st.last_sell_step < COOLDOWN:
            return HOLD

        want_in = trend_up
        if not want_in and not self.traded_once and st.steps >= EARLY_AFTER:
            # Guaranteed early trade: a mild up-move is enough.
            if len(st.closes) > FAST_N and st.closes[-1] - st.closes[-FAST_N - 1] > EARLY_MOVE:
                want_in = True
        if not want_in:
            return HOLD

        # Volatility-aware size: jumpy asset -> smaller bite.
        pct = BUY_BASE
        if vol > 0.02:
            pct = BUY_MIN
        elif vol < 0.008:
            pct = BUY_MAX
        # Cap the spend by the cash actually held.
        spend = eq * pct // 100
        if spend > self.cash:
            pct = self.cash * 100 // eq if eq else 0
            spend = eq * pct // 100
        if pct < BUY_MIN or spend <= 0:
            return HOLD
        # Account for other buys still waiting to fill on other assets.
        reserved = 0
        for n, other in self.assets.items():
            if n != asset and other.pending is not None and other.pending[0] == "buy":
                reserved += other.pending[2]
        if spend + reserved > self.cash:
            pct = max(0, (self.cash - reserved) * 100 // eq) if eq else 0
            spend = eq * pct // 100
            if pct < BUY_MIN or spend <= 0:
                return HOLD
        st.pending = ("buy", t, spend, close)
        return {"action": "buy", "pct": pct}

    def _latest_closes(self):
        out = {}
        for n, st in self.assets.items():
            if st.closes:
                out[n] = int(round(math.exp(st.closes[-1])))
        return out

    def step_count(self):
        # Steps are counted per asset; use the max candles seen for any asset.
        return max((st.steps for st in self.assets.values()), default=0)


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
