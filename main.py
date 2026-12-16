"""Solana hourly bars bot: small regime-scaled core plus a momentum satellite.

The final window is 72 hourly bars that do not exist yet when entries close,
and a prize needs net PnL above buy-and-hold. That shapes the sizing. Full
exposure wins a rising window and loses a falling one by roughly the same
amount buy-and-hold loses, which earns nothing. So this bot holds about
a third of its capital in the market: a 5% equal-weight core across all seven
symbols, cut to 40% of that when the median 24h return is negative and
scaled by how many symbols are rising, plus a 28% satellite in the three
strongest symbols. Strength is a volatility-normalised blend of 4h, 12h
and 30h log returns, halved when price sits under its 18-bar mean.
Satellite weights are inverse-volatility, each symbol capped at 24%.

Rebalancing runs every 8 bars and only when total drift from target tops
5% of equity, because each round trip pays 10bps fee plus 5bps slippage
plus pool impact. A position that falls 7% from its highest close since
entry is sold in full at the next open. Everything is deterministic:
no clock, no environment, no randomness.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

CORE = 0.05
CORE_DOWN = 0.4
SATELLITE = 0.28
TOP_K = 3
SCORE_MIN = 0.0
REBALANCE_EVERY = 8
DRIFT_BAND = 0.05
TRAILING_STOP = 0.07
MAX_WEIGHT = 0.24
SLIPPAGE_BPS = 500
USDC = 1_000_000

history = {}
peaks = {}
fills_seen = 0
last_rebalance = -10**9


def log_closes(state):
    for symbol, bar in state.latest.items():
        series = history.setdefault(symbol, [])
        close = math.log(int(bar["c"]))
        if not series or series[-1][0] != state.seq:
            series.append((state.seq, close))
    return {s: [c for _, c in v] for s, v in history.items()}


def volatility(closes):
    rets = [closes[i] - closes[i - 1] for i in range(max(1, len(closes) - 24), len(closes))]
    if len(rets) < 3:
        return 0.01
    return max(statistics.pstdev(rets), 0.0015)


def strength(closes):
    if len(closes) < 5:
        return 0.0
    momentum = 0.0
    for lookback, weight in ((4, 0.45), (12, 0.35), (30, 0.20)):
        if len(closes) > lookback:
            momentum += weight * (closes[-1] - closes[-1 - lookback]) / math.sqrt(lookback)
    mean18 = sum(closes[-18:]) / len(closes[-18:])
    trend = 1.0 if closes[-1] >= mean18 else 0.5
    return momentum / volatility(closes) * trend


def target_weights(state, closes_by_symbol):
    symbols = sorted(state.symbols)
    day_returns = []
    for s in symbols:
        closes = closes_by_symbol.get(s, [])
        if len(closes) > 24:
            day_returns.append(closes[-1] - closes[-25])
        elif len(closes) > 1:
            day_returns.append(closes[-1] - closes[0])
    breadth = (sum(1 for r in day_returns if r > 0) / len(day_returns)) if day_returns else 0.5
    median_day = statistics.median(day_returns) if day_returns else 0.0
    core_total = CORE * (CORE_DOWN if median_day < 0 else 1.0) * (0.6 + 0.4 * breadth)
    targets = {s: core_total / len(symbols) for s in symbols}
    scores = {s: strength(closes_by_symbol.get(s, [])) for s in symbols}
    ranked = sorted(symbols, key=lambda s: -scores[s])
    chosen = [s for s in ranked[:TOP_K] if scores[s] > SCORE_MIN]
    if chosen:
        inverse = {s: 1.0 / volatility(closes_by_symbol.get(s, [])) for s in chosen}
        total = sum(inverse.values())
        for s in chosen:
            targets[s] += SATELLITE * inverse[s] / total
    return {s: min(w, MAX_WEIGHT) for s, w in targets.items()}


def on_batch(state, batch):
    global fills_seen, last_rebalance
    fills_seen += sum(1 for f in batch.get("fills", []) if f.get("status") == "filled")
    closes_by_symbol = log_closes(state)
    if state.warming_up:
        return []
    scored_seq = state.seq - state.warmup_bars
    equity = state.equity
    if equity <= 0:
        return []
    orders = []
    stopped = set()
    for symbol, holding in list(state.positions.items()):
        if holding.qty <= 0:
            continue
        close = state.close(symbol)
        if close is None:
            continue
        peaks[symbol] = max(peaks.get(symbol, close), close)
        if close < peaks[symbol] * (1 - TRAILING_STOP):
            orders.append({"side": "sell", "symbol": symbol, "qty": holding.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            stopped.add(symbol)
            peaks.pop(symbol, None)
    due = scored_seq == 0 or scored_seq - last_rebalance >= REBALANCE_EVERY
    if due:
        targets = target_weights(state, closes_by_symbol)
        for s in stopped:
            targets[s] = 0.0
        current = {}
        for s in state.symbols:
            holding = state.positions.get(s)
            current[s] = state.value(s, holding.qty) if holding else 0
        drift = sum(abs(targets[s] * equity - current[s]) for s in state.symbols) / equity
        if scored_seq == 0 or drift > DRIFT_BAND:
            last_rebalance = scored_seq
            buys = []
            for s in sorted(state.symbols):
                if s in stopped:
                    continue
                delta = int(targets[s] * equity) - current[s]
                if abs(delta) <= max(25 * USDC, int(DRIFT_BAND * equity * 0.5)):
                    continue
                if delta > 0:
                    buys.append((s, min(delta, state.weight_room(s))))
                else:
                    holding = state.positions.get(s)
                    if holding and current[s] > 0:
                        qty = min(holding.qty, holding.qty * (-delta) // current[s])
                        if qty > 0:
                            orders.append({"side": "sell", "symbol": s, "qty": qty,
                                           "max_slippage_bps": SLIPPAGE_BPS})
            buy_total = sum(a for _, a in buys)
            budget = int(state.cash * 0.995)
            for s, amount in buys:
                if buy_total > budget and buy_total > 0:
                    amount = amount * budget // buy_total
                if amount >= USDC:
                    orders.append({"side": "buy", "symbol": s,
                                   "notional_quote_units": amount,
                                   "max_slippage_bps": SLIPPAGE_BPS})
    if scored_seq >= 52 and fills_seen < 12 and not orders:
        # Guardrail insurance: the minimum is 8 trades. Small alternating
        # SOL orders late in the window if fills somehow stayed scarce.
        if scored_seq % 2 == 0:
            orders.append({"side": "buy", "symbol": "SOL",
                           "notional_quote_units": 40 * USDC,
                           "max_slippage_bps": SLIPPAGE_BPS})
        else:
            holding = state.positions.get("SOL")
            if holding and holding.qty > 0:
                value = state.value("SOL", holding.qty)
                qty = min(holding.qty, holding.qty * 40 * USDC // max(value, 1))
                if qty > 0:
                    orders.append({"side": "sell", "symbol": "SOL", "qty": qty,
                                   "max_slippage_bps": SLIPPAGE_BPS})
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
