# Strategy

Score is final BTC times (1 - worst drawdown), so a loss is charged twice:
once in the final balance and once in the drawdown multiplier. Holding a
volatile asset through ordinary noise therefore costs score even when the
price ends where it started, and every trade pays 0.3% on each side. The
bot is built around that arithmetic: sit in BTC, trade rarely, size
modestly, and only when the evidence for a continuing move is broad.

## Entry

At most one position, in one of ETH, SOL or RAY quoted against BTC, and at
most three entries in the 288-step window. An entry needs all of:

- an 8-hour return against BTC of at least +1.8%, still rising over the
  last 4 hours (+0.6% or more) and over the last hour, without a vertical
  1-hour spike (over +3% is not chased);
- the move large against the asset's own recent volatility
  (8-hour return at least 0.9 times its volatility over that span);
- price above its 12-step EMA and within 0.3% of its 8-hour high, so it
  is a breakout rather than a bounce that is rolling over;
- breadth: at least two of the three assets up at least 0.8% against BTC
  over 4 hours. A single asset spiking alone is treated as noise;
- the candidate is the strongest asset on a volatility-adjusted basis, so
  the most volatile asset does not win by noise alone.

Size is 30% of total holdings, or 50% when the 8-hour move is at least
+3% with a volatility ratio of at least 1.3. No fresh entries in the last
2 hours, and a 24-step cooldown after any exit. After realised losses
pass 1.5% of the starting BTC, only the strong form of the signal may
trade again.

## Exit

Whichever fires first, selling the whole position:

- a trailing stop 2.2% below the highest close since entry;
- a hard stop 2.2% below the fill price;
- a trend break on the entry's own scale: 4-hour return negative and
  price below its 32-step EMA;
- a 30-hour time stop.

A position still open at the end is closed by the ledger's final sale at
the same fee, so there is no need to exit merely because the window ends.

## Eligibility

An entry with no filled trade ranks below every traded entry and takes no
prize. If nothing has filled by step 260, the bot makes one minimum-size
(20%) trade in the calmest asset and sells it again a step later, keeping
the exposure to about one candle; very late in the window any asset will
do if the calmest one's candles have gone missing.

## Ledger mirror

The bot mirrors the ledger exactly in integer pBTC: pending orders fill
at the asset's next candle open (and are dropped if that candle is
missing), the 0.3% fee is applied the same way, and total holdings are
computed as the grader computes them. It is deterministic, reads only
stdin, writes only the decision lines, and uses no network, clock or
randomness, so the two grading executions agree.
