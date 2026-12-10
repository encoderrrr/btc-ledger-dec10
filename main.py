#!/usr/bin/env python3
"""BTC Ledger bot: selective trend following against BTC, capital first.

Protocol (agent-fun/btc-ledger/v1): one JSON candle line per asset on stdin,
exactly one JSON decision line on stdout per candle, nothing else. Prices are
integer pBTC per whole unit. A buy/sell pct is a percent of total holdings,
fills at the asset's next candle open, and pays a 0.3% fee.

The score is final BTC times (1 - worst drawdown), so a loss is charged
twice: once in the final balance and once in the drawdown multiplier. The
bot therefore sits in BTC most of the time, holds at most one position, and
only buys the strongest of ETH/SOL/RAY when that asset is in a clear
multi-hour uptrend against BTC. Exits are mechanical: a trailing stop, a
trend break, a hard stop, or a time stop. If no trade has filled late in
the window, one minimum-size trade in the calmest asset secures prize
eligibility (an entry with no filled trade ranks below every traded entry).

The bot mirrors the ledger exactly (integer pBTC, pending orders filling
at the next open, the 0.3% fee), so its view of total holdings matches the
grader's. It is deterministic: no clock, no randomness, no network.
"""

import json
import math
import sys

ASSETS = ("ETH", "SOL", "RAY")
START_PBTC = 1_000_000_000_000
QTY_PER_UNIT = 10 ** 12
STEP_MS = 900_000
TOTAL_STEPS = 288

# Entry: a clear multi-hour uptrend in the strongest asset, confirmed by
# breadth (another asset also rising against BTC). A lone spike in the most
# volatile asset is usually noise; alt strength against BTC that matters
# tends to show up in more than one asset at once.
WARMUP = 33                # closes needed before any entry (32-step return)
RET_LONG = 32              # 8 hours
RET_MID = 16               # 4 hours
RET_SHORT = 4              # 1 hour
MIN_RET_LONG = 0.018       # at least +1.8% over 8h against BTC
MIN_RET_MID = 0.006        # and still rising over the last 4h
MIN_Z = 0.90               # ... and large versus the asset's own volatility
MAX_RET_SHORT = 0.030      # do not chase a vertical 1h spike
BREADTH_RET = 0.008        # at least two assets up this much over 4h
SIZE_BASE = 30             # percent of total holdings
SIZE_STRONG = 50           # percent when the trend is unusually clear
STRONG_RET_LONG = 0.030
STRONG_Z = 1.3

# Exit: whichever fires first.
TRAIL_STOP = 0.022         # give back at most 2.2% from the peak close
HARD_STOP = 0.022          # or 2.2% below the fill price
MAX_HOLD_STEPS = 120       # 30 hours, then re-evaluate from flat
COOLDOWN_STEPS = 24         # pause after an exit before re-entering
MAX_ENTRIES = 3
LOSS_BUDGET = 0.015        # after -1.5% realised, only strong signals trade

# Eligibility: one minimum trade late in the window if nothing filled yet.
FORCE_STEP = 260           # step index (0-based) to start the forced trade
FORCE_HOLD_STEPS = 1       # sell it again this many steps later
ENTRY_DEADLINE = 280       # no fresh trend entries in the last 2 hours
FORCE_PCT = 20


def ema(values, span):
    k = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out += k * (v - out)
    return out


def log_sd(closes, span=32):
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(max(1, len(closes) - span), len(closes))
            if closes[i] > 0 and closes[i - 1] > 0]
    if len(rets) < 4:
        return 0.004
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return max(math.sqrt(var), 0.0005)


class Bot:
    def __init__(self):
        self.closes = {a: [] for a in ASSETS}
        self.latest_close = {}
        self.btc = START_PBTC
        self.qty = {a: 0 for a in ASSETS}       # 1e-12 units
        self.pending = []                        # orders awaiting next open
        self.step = -1
        self.last_t = None
        self.trades_filled = 0
        self.entries = 0
        self.cooldown_until = -1
        self.position_asset = None
        self.entry_fill_price = None
        self.entry_step = None
        self.peak_close = None
        self.forced_asset = None
        self.forced_sell_step = None
        self.realised_equity = START_PBTC        # equity when last flat

    # --- ledger mirror -------------------------------------------------
    def equity(self):
        total = self.btc
        for a in ASSETS:
            if self.qty[a] and a in self.latest_close:
                total += self.qty[a] * self.latest_close[a] // QTY_PER_UNIT
        return total

    def settle_pending(self, asset, t, open_price):
        """Fill or drop pending orders for `asset` as its new candle lands."""
        still = []
        for order in self.pending:
            if order["asset"] != asset:
                still.append(order)
                continue
            if order["expect_t"] != t:
                continue  # no candle at the next step: never fills
            if order["action"] == "buy":
                spend = order["spend"]
                got = (spend * 9970 // 10000) * QTY_PER_UNIT // open_price
                if got > 0:
                    self.btc -= spend
                    self.qty[asset] += got
                    self.trades_filled += 1
                    self.entry_fill_price = open_price
                    self.entry_step = self.step
                    self.peak_close = open_price
            else:
                sell_qty = min(order["qty"], self.qty[asset])
                if sell_qty > 0:
                    value = sell_qty * open_price // QTY_PER_UNIT
                    self.btc += value * 9970 // 10000
                    self.qty[asset] -= sell_qty
                    self.trades_filled += 1
                    if self.qty[asset] == 0 and self.position_asset == asset:
                        self.position_asset = None
                        self.entry_fill_price = None
                        self.peak_close = None
                        self.cooldown_until = self.step + COOLDOWN_STEPS
                        self.realised_equity = self.equity()
        self.pending = still

    def place_buy(self, asset, pct, t):
        spend = self.equity() * pct // 100
        reserved = sum(o["spend"] for o in self.pending if o["action"] == "buy")
        if spend <= 0 or spend > self.btc - reserved:
            return {"action": "hold"}
        self.pending.append({"asset": asset, "action": "buy", "spend": spend,
                             "expect_t": t + STEP_MS})
        self.position_asset = asset
        self.entries += 1
        return {"action": "buy", "pct": pct}

    def place_sell_all(self, asset, t):
        if self.qty[asset] <= 0:
            return {"action": "hold"}
        self.pending.append({"asset": asset, "action": "sell",
                             "qty": self.qty[asset], "expect_t": t + STEP_MS})
        return {"action": "sell", "pct": 100}

    # --- signals -------------------------------------------------------
    def ret(self, asset, n):
        closes = self.closes[asset]
        if len(closes) <= n or closes[-1 - n] <= 0:
            return None
        return closes[-1] / closes[-1 - n] - 1.0

    def strength(self, asset):
        """Volatility-adjusted 8h return against BTC, or None if too early."""
        r_long = self.ret(asset, RET_LONG)
        if r_long is None or len(self.closes[asset]) < WARMUP:
            return None
        sd = log_sd(self.closes[asset])
        return r_long / (sd * math.sqrt(RET_LONG))

    def entry_signal(self, asset, strong_only=False):
        closes = self.closes[asset]
        if len(closes) < WARMUP:
            return 0
        r_long = self.ret(asset, RET_LONG)
        r_mid = self.ret(asset, RET_MID)
        r_short = self.ret(asset, RET_SHORT)
        if r_long is None or r_mid is None or r_short is None:
            return 0
        if r_long < MIN_RET_LONG or r_mid < MIN_RET_MID:
            return 0
        if r_short <= 0 or r_short > MAX_RET_SHORT:
            return 0
        if closes[-1] <= ema(closes[-32:], 12):
            return 0
        # Near the top of its recent range: a breakout, not a bounce that
        # is already rolling over.
        if closes[-1] < 0.997 * max(closes[-RET_LONG:]):
            return 0
        z = self.strength(asset)
        if z is None or z < MIN_Z:
            return 0
        # Breadth: at least two of the three assets rising against BTC
        # over 4h. A single asset spiking alone is not traded.
        rising = sum(
            1 for other in ASSETS
            if (self.ret(other, RET_MID) or 0.0) >= BREADTH_RET)
        if rising < 2:
            return 0
        # Only the strongest asset, judged volatility-adjusted so the most
        # volatile asset does not win by noise alone.
        for other in ASSETS:
            if other == asset:
                continue
            z_other = self.strength(other)
            if z_other is not None and z_other > z + 0.15:
                return 0
        strong = r_long >= STRONG_RET_LONG and z >= STRONG_Z
        if strong_only and not strong:
            return 0
        return SIZE_STRONG if strong else SIZE_BASE

    def exit_signal(self, asset):
        closes = self.closes[asset]
        close = closes[-1]
        if self.peak_close is not None:
            self.peak_close = max(self.peak_close, close)
            if close <= self.peak_close * (1.0 - TRAIL_STOP):
                return True
        if self.entry_fill_price and close <= self.entry_fill_price * (1.0 - HARD_STOP):
            return True
        if self.entry_step is not None and self.step - self.entry_step >= MAX_HOLD_STEPS:
            return True
        # Trend break on the same 8h scale the entry used; a shorter
        # trigger whipsaws out of a trend that is still intact.
        r16 = self.ret(asset, RET_MID)
        if r16 is not None and r16 < 0 and close < ema(closes[-48:], 32):
            return True
        return False

    # --- one candle ----------------------------------------------------
    def decide(self, msg):
        asset = msg.get("asset")
        if asset not in ASSETS:
            return {"action": "hold"}
        try:
            t = int(msg["t"])
            open_price = int(msg["open"])
            close = int(msg["close"])
        except (KeyError, TypeError, ValueError):
            return {"action": "hold"}
        if open_price <= 0 or close <= 0:
            return {"action": "hold"}
        if t != self.last_t:
            self.step += 1
            self.last_t = t
        self.settle_pending(asset, t, open_price)
        self.closes[asset].append(close)
        self.latest_close[asset] = close

        # A pending order means we are already committed this step.
        if any(o["asset"] == asset for o in self.pending):
            return {"action": "hold"}

        # Forced eligibility trade: close it on schedule.
        if self.forced_asset == asset and self.qty[asset] > 0:
            if self.step >= (self.forced_sell_step or 0):
                return self.place_sell_all(asset, t)
            return {"action": "hold"}

        # Manage an open position.
        if self.position_asset == asset and self.qty[asset] > 0:
            if self.exit_signal(asset):
                return self.place_sell_all(asset, t)
            return {"action": "hold"}
        if self.position_asset is not None:
            # Position (or pending buy) in another asset: stay concentrated.
            if self.qty[self.position_asset] > 0 or self.pending:
                return {"action": "hold"}
            self.position_asset = None  # its buy never filled

        # Flat: look for an entry. After realised losses pass the budget,
        # only an unusually clear trend may trade again -- stopping for
        # good would forfeit the one real move the window may still hold.
        if (self.entries < MAX_ENTRIES and self.step >= self.cooldown_until
                and self.step <= ENTRY_DEADLINE):
            strong_only = (
                self.realised_equity < START_PBTC * (1.0 - LOSS_BUDGET))
            pct = self.entry_signal(asset, strong_only=strong_only)
            if pct:
                return self.place_buy(asset, pct, t)

        # Nothing has filled and the window is nearly over: one minimum
        # trade in the calmest asset so the entry is prize-eligible.
        if (self.trades_filled == 0 and not self.pending
                and self.step >= FORCE_STEP and self.step < TOTAL_STEPS - 8
                and len(self.closes[asset]) >= 9):
            calmest = min(ASSETS, key=lambda a: log_sd(self.closes[a])
                          if len(self.closes[a]) >= 9 else 9.9)
            # Very late, any asset will do: eligibility beats calmness if
            # the calmest asset's candles have gone missing.
            if asset == calmest or self.step >= TOTAL_STEPS - 12:
                self.forced_asset = asset
                self.forced_sell_step = self.step + FORCE_HOLD_STEPS
                return self.place_buy(asset, FORCE_PCT, t)
        return {"action": "hold"}


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        # Every line gets exactly one answer, even a malformed one.
        try:
            msg = json.loads(line)
        except ValueError:
            msg = {}
        if not isinstance(msg, dict):
            msg = {}
        decision = bot.decide(msg)
        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
