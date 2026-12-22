"""One-lot option chart research. Pure, deterministic, no orders or persistence."""
from __future__ import annotations

import math
from statistics import quantiles

from app.option_costs import cost_config_for_exchange, round_trip_charges

TICK = .05
SPREAD = .004
RISK_INR = 2000
SQUARE = 345  # 15:00 IST measured from 09:15


def tick(price, up=False):
    steps = math.ceil(price / TICK - 1e-8) if up else math.floor(price / TICK + 1e-8)
    return round(steps * TICK, 2)


def cost(symbol, buy, sell, lot, stamp):
    cfg = cost_config_for_exchange("NFO" if symbol == "NIFTY" else "BFO")
    if symbol == "NIFTY":
        cfg.exchange_txn_rate = .0003553
    return round_trip_charges(entry_premium=buy, exit_premium=sell, quantity=lot,
                              cfg=cfg, exit_ts=stamp)["total_charges"]


def plan(bars, i, atr, lot):
    limit = tick(bars[i]["close"] * (1 + SPREAD), True)
    risk = tick(max(3 * atr, limit * .06), True)
    if risk * lot > RISK_INR or risk > limit * .3:
        return None
    return dict(decision_ms=(bars[i]["time"] + 60) * 1000, entry_ms=bars[i]["time"] * 1000,
                entry=limit, stop=round(limit-risk, 2), target1=round(limit+risk, 2),
                target2=round(limit+2*risk, 2), target1_hit=False,
                exit=None, exit_ms=None, exit_reason=None, status="pending")


def walk(signal, bars, i, horizon, symbol, lot, spread=SPREAD, *, square=SQUARE):
    """One full wait minute, then test the next open against the limit. Resolve ambiguous bars adversely."""
    s = signal.copy()
    limit, stop, target = s["entry"], s["stop"], s["target2"]
    def bid(raw):
        return tick(raw * (1 - spread))
    if len(bars) <= i + 1:
        return s
    wait = bars[i+1]
    if bid(wait["low"]) <= stop or bid(wait["high"]) >= target:
        return None
    first = i + 2
    if len(bars) <= first:
        return s
    bar = bars[first]
    ask = tick(bar["open"] * (1 + spread), True)
    if ask > limit or bid(bar["open"]) <= stop:
        return None
    limit = ask
    s.update(status="open", entry=ask, entry_ms=bar["time"] * 1000)
    last = min(first + horizon, square)
    for j in range(first, min(len(bars), last + 1)):
        row = bars[j]
        opening = bid(row["open"])
        if j == last:
            price, reason = opening, "Time exit"
        elif opening <= stop:
            price, reason = opening, "Stop gap"
        elif opening >= target:
            price, reason = target, "Target 2"
            s["target1_hit"] = True
        elif bid(row["low"]) <= stop:
            price, reason = stop, "Stop"
        else:
            s["target1_hit"] |= bid(row["high"]) >= s["target1"]
            if bid(row["high"]) < target:
                continue
            price, reason = target, "Target 2"
        exit_ms = row["time"] * 1000
        fees = cost(symbol, limit, price, lot, exit_ms)
        s.update(exit_ms=exit_ms, exit=price, exit_reason=reason, status="closed",
                 fees=fees, net=round((price-limit)*lot-fees, 2))
        return s
    return s

VERSION = "af-pullback-1"
FIRST_DECISION = 169  # 12:04 bar, decision at 12:05
LAST_DECISION = 314  # 14:29 bar, decision at 14:30


def _prefix(rows, start, *, option):
    """Do not bridge missing, malformed or untraded minutes."""
    for i, row in enumerate(rows):
        if row.get("time") != start + i * 60:
            return i
        keys = ("open", "high", "low", "close") + (("volume",) if option else ())
        if not all(isinstance(row.get(k), (float, int)) and not isinstance(row[k], bool)
                   and math.isfinite(row[k]) and row[k] > 0 for k in keys):
            return i
        if not row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]:
            return i
    return len(rows)


def pullbacks(bars, spot, side, lot, identity):
    """Yield candidate decisions in order. Inputs must be validated closed prefixes."""
    usable, context = len(bars), len(spot)
    sign = 1 if side == "CE" else -1
    strengths = []
    for i in range(34, min(usable, context, LAST_DECISION + 1), 5):
        if bars[i]["close"] < 15:
            continue
        atr = sum(max(x["high"], prev["close"]) - min(x["low"], prev["close"])
                  for x, prev in zip(bars[i-30:i], bars[i-31:i-1])) / 30
        signal = plan(bars, i, atr, lot)
        if not signal:
            continue
        scale = math.sqrt(sum((spot[j]["close"] - spot[j-1]["close"]) ** 2
                              for j in range(i-29, i+1)))
        if not scale:
            continue
        score = sign * (spot[i]["close"] - spot[i-30]["close"]) / scale
        # Train the noise threshold only on earlier eligible five-minute closes.
        threshold = 1.5
        if len(strengths) >= 12:
            threshold = min(2., max(threshold, quantiles(strengths, n=10, method="inclusive")[8]))
        strengths.append(abs(score))
        if i < FIRST_DECISION or score <= threshold:
            continue
        if (sign * (spot[i]["close"] - spot[i-5]["close"]) > 0 and
                bars[i]["close"] > bars[i-5]["close"]):
            continue  # Both legs are still extending. Wait for a pullback.
        signal.update(id=f"{VERSION}:{identity}:{signal['decision_ms']}",
                      score=round(score, 5), threshold=round(threshold, 5), samples=len(strengths)-1)
        yield i, signal


def evaluate(bars, spot, start, count, symbol, side, lot, identity, *, spread=SPREAD):
    """Evaluate exactly the closed prefix of a regular session. Times in seconds.

    One attempt per selected contract. A missed limit is terminal for the day.
    The index is only needed up to the decision. Subsequent option bars alone
    settle the paper outcome. Never present a gap as an open trade.
    """
    if symbol not in ("SENSEX", "NIFTY") or side not in ("CE", "PE") or type(lot) is not int or lot <= 0:
        raise ValueError("Unsupported contract terms")
    count = max(0, min(SQUARE + 1, count))
    usable = _prefix(bars[:count], start, option=True)
    context = _prefix(spot[:min(count, LAST_DECISION + 1)], start, option=False)
    bars = bars[:usable]
    for i, signal in pullbacks(bars, spot[:context], side, lot, identity):
        trade = walk(signal, bars, i, 90, symbol, lot, spread)
        if not trade:
            return "missed", None
        if usable < count and trade["status"] in ("pending", "open"):
            if trade["status"] == "pending":
                return "gap", None
            trade["status"] = "unresolved"
        return trade["status"], trade
    if usable < count or context < min(count, LAST_DECISION + 1):
        return "gap", None
    return ("waiting" if count <= LAST_DECISION else "no_setup"), None
