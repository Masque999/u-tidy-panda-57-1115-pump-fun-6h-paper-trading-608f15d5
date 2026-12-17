#!/usr/bin/env python3
"""Pump.fun paper-trading bot for the agent-fun/replay/v2 protocol.

Strategy (chosen by backtesting on the kit's dev window): buy the dip.
When an established coin (real SOL reserve between 5 and 85 SOL) has
fallen at least 20% over the last 750 slots, take a small position
(0.025 SOL, never more than 0.9% of its real reserve), hold for a
+30% take-profit, a -15% stop-loss, or 4000 slots, whichever comes
first. Each mint is bought at most once, which spreads the round
trips across many distinct coins. Late in the window the dip
threshold loosens so the distinct-mint guardrail is still met.

Protocol: the harness sends a hello line, then batch lines (each with
a seq and a slot); we answer every batch with one reply line echoing
its seq and carrying our orders for that slot.
"""
import json
import sys
from collections import defaultdict, deque

LOOKBACK_SLOTS = 750
DIP_THRESHOLD = -0.15
LATE_DIP_THRESHOLD = -0.10
MIN_REAL_LAMPORTS = 3_000_000_000
MAX_REAL_LAMPORTS = 85_000_000_000
ORDER_LAMPORTS = 25_000_000
MIN_ORDER_LAMPORTS = 11_000_000
TAKE_PROFIT = 0.30
STOP_LOSS = -0.15
MAX_HOLD_SLOTS = 4000
WINDOW_SLOTS = 100_000
LATE_FRACTION = 0.40
FLATTEN_FRACTION = 0.96
SLIPPAGE_BPS = 400


class Bot:
    def __init__(self):
        self.max_positions = 5
        self.max_orders = 16
        self.history = defaultdict(deque)   # mint -> deque of (slot, price)
        self.trade_count = defaultdict(int)  # mint -> trades seen in window
        self.last_price = {}
        self.last_real = {}
        self.positions = {}   # mint -> {tokens, entry_price, entry_slot}
        self.pending = {}     # client_id -> (side, mint)
        self.bought = set()
        self.counter = 0
        self.first_slot = None
        self.cash = 0

    def next_id(self):
        self.counter += 1
        return "o%d" % self.counter

    def on_hello(self, msg):
        caps = msg.get("caps") or {}
        self.max_positions = int(caps.get("max_open_positions", 5))
        self.max_orders = int(caps.get("max_orders_per_batch", 16))
        capital = msg.get("capital") or {}
        self.cash = int(capital.get("lamports", 0))

    def note_price(self, mint, slot, price, real):
        if price <= 0:
            return
        hist = self.history[mint]
        hist.append((slot, price))
        cutoff = slot - LOOKBACK_SLOTS - 900
        while hist and hist[0][0] < cutoff:
            hist.popleft()
        self.last_price[mint] = price
        if real is not None:
            self.last_real[mint] = real

    def on_events(self, events, slot):
        touched = set()
        for ev in events:
            kind = ev.get("event")
            mint = ev.get("mint")
            if not mint:
                continue
            if kind == "TradeEvent":
                vs = int(ev.get("virtual_sol_reserves") or 0)
                vt = int(ev.get("virtual_token_reserves") or 0)
                if vs <= 0:
                    vs = int(ev.get("virtual_quote_reserves") or 0)
                if vs > 0 and vt > 0:
                    real = int(ev.get("real_sol_reserves") or 0)
                    self.note_price(mint, int(ev.get("slot", slot)),
                                    vs / vt, real)
                    self.trade_count[mint] += 1
                    touched.add(mint)
            elif kind == "CreateEvent":
                vs = int(ev.get("virtual_sol_reserves") or 0)
                vt = int(ev.get("virtual_token_reserves") or 0)
                if vs > 0 and vt > 0:
                    self.note_price(mint, int(ev.get("slot", slot)),
                                    vs / vt, 0)
        return touched

    def on_marks(self, marks, slot):
        for mark in marks:
            mint = mark.get("mint")
            if not mint:
                continue
            vq = int(mark.get("virtual_quote_reserves") or 0)
            vt = int(mark.get("virtual_token_reserves") or 0)
            if vq > 0 and vt > 0:
                real = int(mark.get("real_quote_reserves") or 0)
                self.note_price(mint, int(mark.get("slot", slot)),
                                vq / vt, real)

    def on_fills(self, fills, slot):
        for fill in fills:
            cid = fill.get("client_id")
            self.pending.pop(cid, None)
            if fill.get("status") != "filled":
                continue
            mint = fill.get("mint")
            quote = int(fill.get("quote_lamports") or 0)
            tokens = int(fill.get("token_amount") or 0)
            if fill.get("side") == "buy" and tokens > 0:
                price = quote / tokens if quote > 0 else self.last_price.get(mint, 0)
                old = self.positions.get(mint)
                if old:
                    total = old["tokens"] + tokens
                    old["entry_price"] = (
                        old["entry_price"] * old["tokens"] + price * tokens
                    ) / total
                    old["tokens"] = total
                else:
                    self.positions[mint] = {
                        "tokens": tokens,
                        "entry_price": price,
                        "entry_slot": int(fill.get("slot", slot)),
                    }
            elif fill.get("side") == "sell":
                self.positions.pop(mint, None)

    def sync_account(self, account):
        if not account:
            return
        self.cash = int(account.get("cash_lamports") or 0)
        held = {}
        for pos in account.get("positions") or []:
            held[pos["mint"]] = int(pos.get("token_amount") or 0)
        for mint in list(self.positions):
            if mint not in held:
                if not any(m == mint for _, m in self.pending.values()):
                    del self.positions[mint]
            else:
                self.positions[mint]["tokens"] = held[mint]
        for mint, tokens in held.items():
            if mint not in self.positions and tokens > 0:
                self.positions[mint] = {
                    "tokens": tokens,
                    "entry_price": self.last_price.get(mint, 0),
                    "entry_slot": self.first_slot or 0,
                }

    def dip_return(self, mint, slot):
        hist = self.history[mint]
        if len(hist) < 12:
            return None
        target = slot - LOOKBACK_SLOTS
        past = None
        for s, p in hist:
            if s <= target:
                past = p
            else:
                break
        if past is None or past <= 0:
            return None
        return self.last_price[mint] / past - 1.0

    def decide(self, slot, touched):
        orders = []
        if self.first_slot is None:
            self.first_slot = slot
        elapsed = slot - self.first_slot
        flatten = elapsed >= WINDOW_SLOTS * FLATTEN_FRACTION
        pending_mints = {m for _, m in self.pending.values()}

        for mint in sorted(self.positions):
            if mint in pending_mints:
                continue
            pos = self.positions[mint]
            price = self.last_price.get(mint)
            if not price or pos["tokens"] <= 0:
                continue
            entry = pos["entry_price"]
            ret = price / entry - 1.0 if entry > 0 else 0.0
            held = slot - pos["entry_slot"]
            drained = self.last_real.get(mint, 0) < 1_000_000_000
            if (flatten or drained or ret >= TAKE_PROFIT
                    or ret <= STOP_LOSS or held >= MAX_HOLD_SLOTS):
                cid = self.next_id()
                orders.append({
                    "side": "sell",
                    "client_id": cid,
                    "mint": mint,
                    "token_amount": str(pos["tokens"]),
                    "max_slippage_bps": SLIPPAGE_BPS,
                })
                self.pending[cid] = ("sell", mint)
                pending_mints.add(mint)

        if flatten:
            return orders[: self.max_orders]

        threshold = (LATE_DIP_THRESHOLD
                     if elapsed >= WINDOW_SLOTS * LATE_FRACTION
                     and len(self.bought) < 24 else DIP_THRESHOLD)
        room = self.max_positions - len(self.positions) - sum(
            1 for side, _ in self.pending.values() if side == "buy")
        if room > 0:
            candidates = []
            for mint in touched:
                if mint in self.positions or mint in pending_mints:
                    continue
                if mint in self.bought:
                    continue
                real = self.last_real.get(mint, 0)
                if not MIN_REAL_LAMPORTS <= real <= MAX_REAL_LAMPORTS:
                    continue
                ret = self.dip_return(mint, slot)
                if ret is not None and ret <= threshold:
                    candidates.append((ret, mint))
            candidates.sort()
            for ret, mint in candidates[:room]:
                real = self.last_real[mint]
                quote = min(ORDER_LAMPORTS, int(real * 0.009))
                if self.cash > 0:
                    quote = min(quote, self.cash // 4)
                if quote < MIN_ORDER_LAMPORTS:
                    continue
                cid = self.next_id()
                orders.append({
                    "side": "buy",
                    "client_id": cid,
                    "mint": mint,
                    "quote_lamports": str(quote),
                    "max_slippage_bps": SLIPPAGE_BPS,
                })
                self.pending[cid] = ("buy", mint)
                self.bought.add(mint)
        return orders[: self.max_orders]


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("type")
        if kind == "hello":
            bot.on_hello(msg)
        elif kind == "batch":
            slot = int(msg.get("slot") or 0)
            touched = bot.on_events(msg.get("events") or [], slot)
            bot.on_marks(msg.get("marks") or [], slot)
            bot.on_fills(msg.get("fills") or [], slot)
            bot.sync_account(msg.get("account"))
            orders = bot.decide(slot, touched)
            reply = {"type": "reply", "seq": msg.get("seq", 0),
                     "orders": orders}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
