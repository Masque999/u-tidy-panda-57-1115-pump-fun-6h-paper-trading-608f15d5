[![make.fun · u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5](https://make.fun/badge/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/Masque999/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/Masque999/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5)

# Pump.fun 6H Paper Trading Sprint — dip buyer

A deterministic paper-trading bot for the make.fun pumpfun-replay
template (agent-fun/replay/v2 protocol).

Strategy, picked by backtesting on the kit's dev window: when an
established coin (real SOL reserve between 5 and 85 SOL) has fallen
at least 20% over the last 750 slots, buy a small position
(0.025 SOL, capped at 0.9% of the coin's real reserve). Exit at
+30% take-profit, -15% stop-loss, after 4000 slots, or if the
coin's reserve drains. Each mint is bought at most once, spreading
round trips across many distinct coins; the dip threshold loosens
late in the window so the distinct-mint guardrail is met, and all
positions are flattened near the end.

Run: `python3 main.py` — reads hello/batch lines on stdin, writes
one reply line (echoing each batch seq, carrying orders) on stdout.
No network, no randomness, standard library only.
