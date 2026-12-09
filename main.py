#!/usr/bin/env python3
"""Pump.fun 6H Paper Sprint bot (agent-fun/replay/v2, stdlib only).

A launch sniper for pump.fun bonding curves. Every coin is watched from its
CreateEvent; in its first few slots the bot reads the opening tape — how big
the creator's own buy was, how many other wallets piled in with it (a launch
bundled by many wallets in its first slot is usually the creator's cluster
waiting to dump), whether the creator has already sold, and how much real SOL
the curve holds — and buys only launches that pass. It takes profit fast,
cuts losers fast, never holds past a few slots, and leaves at once when the
creator sells. Tiny probe round trips keep the run above the guardrail pace
(at least 20 coins, round trips of at least 0.01 SOL) if launches go quiet.

Deterministic by construction: no clock, no environment reads, no randomness;
every iteration follows insertion order, and every order size is an integer
number of lamports. The wire protocol is owned by the vendored SDK shim
(vendor/makefun_bot.py, byte-identical to the kit's sdk/python/makefun_bot.py).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL

# --- launch filters ---------------------------------------------------------
MIN_AGE_SLOTS = 0           # youngest age (slots since create) to buy
MAX_AGE_SLOTS = 5           # oldest age at which a first buy may be decided
STAKE = 80_000_000          # SOL per coin (0.08 SOL), single buy, no adds
MIN_REAL_SOL = 0.4          # real SOL reserves at decision time, lower bound
MAX_REAL_SOL = 30.0         # real SOL reserves at decision time, upper bound
MAX_DEV_BUY = 2_000_000_000  # creator's own buys in the create slot, at most
MAX_BUYERS = 1              # distinct non-creator buyers before entry, at most
BUY_SLIPPAGE_BPS = 10000
SELL_SLIPPAGE_BPS = 10000
CURVE_FEE = 0.0125          # protocol 0.95% + creator 0.30%

# --- exits ------------------------------------------------------------------
TAKE_PROFIT = 0.18          # sell when value is 18% over cost
STOP_LOSS = 0.10            # sell when value is 10% under cost
MAX_HOLD_SLOTS = 15         # never hold past this many slots
EXIT_ON_DEV_SELL = True     # leave at once when the creator sells

# --- guardrail probes -------------------------------------------------------
TARGET_COINS = 25
TARGET_FILLS = 240
PACE_SECONDS = 21600        # 6 hours of block time
PROBE_BUY = 10_000_000      # probe round trip size (0.01 SOL)
MAX_MAIN_POSITIONS = 4      # 5th open-position slot is reserved for probes
MIN_BUY = 10_000_000        # smallest buy worth sending (guardrail floor)


class Coin:
    __slots__ = ("created", "creator", "dev_buy", "buyers", "dev_sold",
                 "last_trade", "done")

    def __init__(self, created, creator):
        self.created = created        # slot of its CreateEvent, None if unseen
        self.creator = creator        # creator wallet, None if unseen
        self.dev_buy = 0              # lamports the creator bought
        self.buyers = {}              # non-creator buyer wallet -> True
        self.dev_sold = False         # the creator sold before entry
        self.last_trade = None
        self.done = False             # never buy it again


class Held:
    __slots__ = ("opened", "peak")

    def __init__(self, opened):
        self.opened = opened
        self.peak = 0


class Strategy:
    def __init__(self):
        self.coins = {}               # mint -> Coin, first-seen order
        self.young = []               # mints in creation order, age <= MAX_AGE
        self.held = {}                # mint -> Held, first-held order
        self.probes = {}              # mint -> True once its probe sell is out
        self.my_fills = 0
        self.my_coins = {}            # mint -> True, first-fill order
        self.first_time = None
        self.last_time = None

    def coin_of(self, mint):
        coin = self.coins.get(mint)
        if coin is None:
            coin = Coin(None, None)
            self.coins[mint] = coin
        return coin

    def close_value(self, state, mint, tokens, tx_fee):
        """Lamports the position is worth if sold now, curve fee deducted."""
        curve = state.curves.get(mint)
        if curve is None:
            return 0
        vq = curve.virtual_quote_reserves
        vt = curve.virtual_token_reserves
        if vt + tokens <= 0:
            return 0
        quote = tokens * vq // (vt + tokens)
        value = int(quote * (1.0 - CURVE_FEE)) - tx_fee
        return max(value, 0)

    def on_batch(self, state, batch):
        now = batch["slot"]
        traded = []                   # mints with a trade this batch, first-seen
        seen_traded = {}
        for fill in batch["fills"]:
            if fill.get("status") == "filled" and not str(fill.get("client_id", "")).startswith("_"):
                self.my_fills += 1
                self.my_coins[fill["mint"]] = True
        for event in batch["events"]:
            block_time = event.get("block_time")
            if block_time is not None:
                if self.first_time is None:
                    self.first_time = block_time
                if self.last_time is None or block_time > self.last_time:
                    self.last_time = block_time
            kind = event["event"]
            if kind == "CreateEvent":
                coin = self.coin_of(event["mint"])
                if coin.created is None:
                    self.young.append(event["mint"])
                coin.created = event["slot"]
                coin.creator = event["creator"]
            elif kind == "TradeEvent":
                coin = self.coin_of(event["mint"])
                coin.last_trade = event["slot"]
                sol = int(event["sol_amount"])
                if coin.creator is not None and event["user"] == coin.creator:
                    if event["is_buy"]:
                        coin.dev_buy += sol
                    else:
                        coin.dev_sold = True
                elif event["is_buy"]:
                    coin.buyers[event["user"]] = True
                if event["mint"] not in seen_traded:
                    seen_traded[event["mint"]] = True
                    traded.append(event["mint"])
            elif kind == "CompleteEvent":
                self.coin_of(event["mint"]).done = True

        marks = {}
        for mark in batch["marks"]:
            marks[mark["mint"]] = mark
        pending_mints = {}
        pending_sell = {}
        for pending in state.pending.values():
            pending_mints[pending.order["mint"]] = True
            if pending.order["side"] == "sell":
                pending_sell[pending.order["mint"]] = True

        orders = []
        cap = state.hello["caps"]["max_orders_per_batch"]
        tx_fee = state.tx_fee_lamports()

        def rq_sol_of(mint):
            mark = marks.get(mint)
            if mark is not None:
                return int(mark["real_quote_reserves"]) / LAMPORTS
            curve = state.curves.get(mint)
            if curve is None:
                return 0.0
            return curve.real_quote_reserves / LAMPORTS

        # --- exits first ----------------------------------------------------
        for mint in list(self.held):
            held = self.held[mint]
            pos = state.positions.get(mint)
            curve = state.curves.get(mint)
            if pos is None:
                if mint not in pending_mints:
                    del self.held[mint]
                    self.coin_of(mint).done = True
                continue
            if curve is None or curve.complete:
                continue
            tokens = int(pos.token_amount)
            cost = int(pos.cost_lamports)
            value = self.close_value(state, mint, tokens, tx_fee)
            if value > held.peak:
                held.peak = value
            exit_now = False
            if value >= int(cost * (1.0 + TAKE_PROFIT)):
                exit_now = True
            if value <= int(cost * (1.0 - STOP_LOSS)):
                exit_now = True
            if now - held.opened >= MAX_HOLD_SLOTS:
                exit_now = True
            if EXIT_ON_DEV_SELL and self.coin_of(mint).dev_sold:
                exit_now = True
            if not exit_now or pending_sell.get(mint):
                continue
            if len(orders) >= cap:
                break
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})

        # --- probe round trips: sell the probe as soon as its buy lands -----
        for mint in list(self.probes):
            pos = state.positions.get(mint)
            curve = state.curves.get(mint)
            if pos is None:
                if mint not in pending_mints:
                    del self.probes[mint]
                continue
            if curve is None or curve.complete or mint in pending_mints:
                continue
            if len(orders) >= cap:
                break
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            self.probes[mint] = True

        # --- snipe fresh launches -------------------------------------------
        free = state.free_cash_lamports()
        slots_left = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
        main_left = MAX_MAIN_POSITIONS - len(self.held)
        # Drop launches too old to snipe (creation order, so prune from front).
        while self.young:
            oldest = self.coins[self.young[0]]
            if oldest.created is not None and now - oldest.created > MAX_AGE_SLOTS:
                oldest.done = True
                self.young.pop(0)
            else:
                break
        for mint in list(self.young):
            if len(orders) >= cap:
                break
            if slots_left <= 0 or main_left <= 0:
                break
            coin = self.coins[mint]
            if coin.done or mint in self.held or mint in self.probes:
                continue
            if mint in pending_mints or mint in state.positions:
                continue
            if coin.created is None:
                continue
            age = now - coin.created
            if age < MIN_AGE_SLOTS or age > MAX_AGE_SLOTS:
                continue
            if coin.dev_sold or coin.dev_buy > MAX_DEV_BUY:
                coin.done = True
                continue
            if len(coin.buyers) > MAX_BUYERS:
                coin.done = True
                continue
            rq_sol = rq_sol_of(mint)
            if rq_sol < MIN_REAL_SOL or rq_sol > MAX_REAL_SOL:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            amount = min(STAKE, state.max_buy_lamports(mint))
            if amount > free - tx_fee:
                amount = free - tx_fee
            if amount < MIN_BUY:
                continue
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": int(amount),
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            free -= amount + tx_fee
            self.held[mint] = Held(now)
            slots_left -= 1
            main_left -= 1

        # --- guardrail pacing: probe when fills or coins lag the pace -------
        if (len(self.probes) < 1 and slots_left > 0
                and self.first_time is not None and self.last_time is not None):
            pace = min(1.0, (self.last_time - self.first_time) / PACE_SECONDS)
            need_coins = len(self.my_coins) < int(TARGET_COINS * pace + 0.999999)
            need_fills = self.my_fills < int(TARGET_FILLS * pace + 0.999999)
            if need_coins or need_fills:
                min_rq = PROBE_BUY * 10000 // state.hello["caps"]["max_order_bps_of_real_reserve"]
                for mint in traded:
                    if len(orders) >= cap or len(self.probes) >= 1:
                        break
                    if mint in self.held or mint in self.probes:
                        continue
                    if mint in pending_mints or mint in state.positions:
                        continue
                    if need_coins and not need_fills and mint in self.my_coins:
                        continue
                    curve = state.curves.get(mint)
                    if curve is None or curve.complete:
                        continue
                    if curve.real_quote_reserves < int(min_rq * 1.5):
                        continue
                    if free < PROBE_BUY + 2 * tx_fee:
                        break
                    orders.append({"side": "buy", "mint": mint,
                                   "quote_lamports": PROBE_BUY,
                                   "max_slippage_bps": BUY_SLIPPAGE_BPS})
                    self.probes[mint] = False
                    free -= PROBE_BUY + tx_fee
        return orders


def main():
    strategy = Strategy()
    makefun_bot.run(strategy.on_batch)


if __name__ == "__main__":
    main()
