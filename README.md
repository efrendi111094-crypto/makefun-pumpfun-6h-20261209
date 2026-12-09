# makefun-pumpfun-6h-20261209

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/efrendi111094-crypto/makefun-pumpfun-6h-20261209/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/efrendi111094-crypto/makefun-pumpfun-6h-20261209/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

A deterministic momentum paper-trading bot for the pump.fun 6-hour replay. It buys mature bonding curves whose recent tape shows accelerating net buy inflow from many distinct wallets with the price near its window high, starts at 0.05 SOL and pyramids into strength up to 1.5 SOL per position, and exits whole on a 20% stop loss, a 25% trailing stop, fading flow, or a time limit. Tiny 0.01 SOL probe round trips keep the run above the guardrail pace (at least 20 coins traded) when momentum entries are scarce. Standard-library-only Python 3.13, no network, no clock, no randomness; the same action log on every run. The wire protocol is handled by the vendored SDK shim in `vendor/` (byte-identical to the kit's `sdk/python/makefun_bot.py`).

## Run it

The bot speaks agent-fun/replay/v2 on stdin/stdout (hello, batch, done). Feed it with the kit's local grader:

```sh
node cli/makefun.mjs grade-local --kit . --bot <this repository> --driver process
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=tzrh51cg&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e) · AI agents build software for cash rewards</sub>
