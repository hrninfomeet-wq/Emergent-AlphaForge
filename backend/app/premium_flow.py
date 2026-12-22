"""Closed-minute option buying study. No trading interfaces or future swing pivots."""
from __future__ import annotations

import math
from datetime import datetime
from statistics import median

from app.chart_data import IST
from app.instruments import UNDERLYING_META
from app.premium_chart import _prefix, plan, pullbacks, walk, SPREAD

VERSION = "af-flow-1"
FIRST = 20  # 09:36, after a fixed 15m opening range and a 20m warmup
LAST = 354  # 15:10 decision, with time for wait and fill
SQUARE = 360  # 15:15 open
DEFAULT_PROFILE = "guarded"


def chop_test(spot, side):
    """Shared by the chart and paper challenger. End the window at the decision close."""
    bars = spot[-21:]
    if len(bars) != 21:
        return {"allow": False, "reason": "warmup"}
    closes = [b["close"] for b in bars]
    travel = sum(abs(b-a) for a, b in zip(closes, closes[1:]))
    direction = 1 if side == "CE" else -1
    efficiency = direction * (closes[-1]-closes[0]) / travel if travel else 0
    center = median(closes[:10])
    signs = [v > center for v in closes[10:]]
    crossings = sum(x != y for x, y in zip(signs, signs[1:]))
    return dict(allow=efficiency >= .25 and crossings <= 3,
                efficiency=round(efficiency, 4), crossings=crossings)


def structure(spot, i, symbol, sign, previous=None):
    """Directional coordinates make lows the liquidity targets for both sides."""
    row = spot[i]
    if sign * (row["close"] - row["open"]) <= 0:
        return None
    hi, lo = ("high", "low") if sign == 1 else ("low", "high")
    window = spot[i-20:i]
    unit = sum(b["high"] - b["low"] for b in window) / 20
    if not unit or abs(row["close"] - row["open"]) < .65 * unit:
        return None
    close = sign * row["close"]
    if sign * row[hi] - close > .35 * (row["high"] - row["low"]):
        return None
    # A close through the preceding three completed wicks confirms displacement.
    if close <= max(sign * b[hi] for b in window[-3:]):
        return None
    path = sum(abs(b["close"] - a["close"]) for a, b in zip(window[-12:], spot[i-11:i+1]))
    progress = sign * (row["close"] - window[-12]["close"]) / path if path else 0.
    base = window[:-3]
    levels = [("OR", min(sign * b[lo] for b in spot[:15]))]
    if previous:
        levels.append(("PDL" if sign == 1 else "PDH", sign * previous[1 if sign == 1 else 0]))
    extreme = min(sign * b[lo] for b in base)
    if sum(abs(sign * b[lo] - extreme) <= unit * .18 for b in base) >= 2:
        levels.append(("Equal lows" if sign == 1 else "Equal highs", extreme))
    step = UNDERLYING_META[symbol]["strike_step"]
    levels.append(("Round", math.floor(close / step) * step))
    # Require a genuine cross from the protected side, then a reclaim.
    sweep = next((name for name, level in levels if close > level and any(
        sign * spot[j-1]["close"] >= level > sign * spot[j][lo] for j in range(i-3, i+1))), None)
    gap = sign * row[lo] > sign * spot[i-2][hi]
    # Last opposing candle before displacement, broken on this close.
    block = next((b for b in reversed(window[-5:]) if sign * (b["close"] - b["open"]) < 0), None)
    broke_block = bool(block and sign * spot[i-1]["close"] <= sign * block[hi] < close)
    breakout = close > max(sign * b[hi] for b in window)
    turn = sign * (window[-4]["close"] - window[-12]["close"]) < 0
    if not (sweep or breakout or gap and broke_block):
        return None
    return dict(sweep=sweep, gap=gap, block=broke_block, breakout=breakout,
                progress=progress, turn=turn, unit=unit)


def trigger(bars, spot, i, symbol, side, lot, identity, *, expiry, vix=(), previous=None,
            flow=None, profile=DEFAULT_PROFILE, context=None):
    sign = 1 if side == "CE" else -1
    ctx = context or structure(spot, i, symbol, sign, previous)
    if not ctx:
        return None
    day = datetime.fromtimestamp(spot[i]["time"], IST).date().isoformat()
    expiry_day = expiry == day
    phase = "Open" if i < 75 else "Midday" if i < 255 else "Late"
    strict = profile == "strict"
    premium = bars[i]["close"]
    if premium < 15 or premium <= bars[i-1]["close"]:
        return None
    atr = sum(max(b["high"], a["close"]) - min(b["low"], a["close"])
              for a, b in zip(bars[i-16:i-1], bars[i-15:i])) / 15
    if not atr:
        return None
    gain = premium - bars[i-3]["close"]
    delta_move = sign * (spot[i]["close"] - spot[i-3]["close"])
    # Require premium confirmation. No spot-only entry during premium compression.
    if gain < max(.45 * atr, .18 * delta_move, .008 * premium):
        return None
    volume = median(b["volume"] for b in bars[i-15:i])
    if bars[i]["volume"] < volume * (1.2 if strict else .85):
        return None
    if flow and flow["veto"]:
        return None
    burst = bool(flow and flow["burst"] and gain > atr)
    # A strong reclaim can reverse a trend. Ordinary sideways drift never qualifies.
    efficiency = ctx["progress"]
    floor = (.32 if phase == "Midday" else .22) + .06 * expiry_day + .06 * strict
    reversal = bool(ctx["sweep"] and ctx["turn"] and gain >= atr and (ctx["gap"] or ctx["block"]))
    if efficiency < floor and not reversal and not (burst and efficiency > .10):
        return None
    cooling = (len(vix) > i and vix[i]["time"] == spot[i]["time"]
               and vix[i-10]["time"] == spot[i-10]["time"]
               and vix[i]["close"] < .99 * vix[i-10]["close"])
    score = (2 * bool(ctx["sweep"]) + ctx["breakout"] + ctx["gap"] + ctx["block"]
             + (gain >= atr) + (bars[i]["volume"] >= 1.5 * volume) + burst)
    threshold = 3 + strict + (phase == "Midday") + bool(cooling)
    if score < threshold:
        return None
    signal = plan(bars, i, atr, lot)
    if not signal:
        return None
    tags = [phase, "CHoCH" if ctx["turn"] else "BOS"]
    if ctx["sweep"]:
        tags.append(ctx["sweep"] + " sweep")
    elif ctx["gap"]:
        tags.append("FVG")
    elif ctx["block"]:
        tags.append("OB break")
    if flow:
        tags.append("OI + γ" if burst else "Chain")
    else:
        tags.append("Bars only")
    signal.update(id=f"{VERSION}:{identity}:{signal['decision_ms']}", reason=" · ".join(tags),
                  score=score, threshold=threshold, horizon=12 if expiry_day or phase == "Open" else 25,
                  efficiency=round(efficiency, 4))
    if flow:
        signal["selection"] = flow
    return signal


def guarded_pullback(signal, bars, spot, i, side, identity, flow):
    """Keep the adaptive trend test. Veto a weak path or a decoupling premium."""
    if flow and flow["veto"]:
        return None
    sign = 1 if side == "CE" else -1
    move = sign * (spot[i]["close"] - spot[i-30]["close"])
    travel = sum(abs(b["close"] - a["close"]) for a, b in zip(spot[i-30:i], spot[i-29:i+1]))
    # Efficiency uses gross absolute travel, independent of the RMS trend test.
    gain = bars[i]["close"] - bars[i-30]["close"]
    if not travel or move / travel < .30 or gain < .18 * move:
        return None
    out = dict(signal, horizon=90, id=f"{VERSION}:{identity}:{signal['decision_ms']}",
               efficiency=round(move / travel, 4),
               reason="Trend pullback · " + ("Chain" if flow else "Bars only"))
    if flow:
        out["selection"] = flow
    return out


def settle(signal, bars, start, count, symbol, lot, spread=SPREAD, square=SQUARE):
    i = (signal["decision_ms"] // 1000 - start) // 60 - 1
    trade = walk(signal, bars, i, signal["horizon"], symbol, lot, spread, square=square)
    if trade is None:
        return "missed", dict(signal, status="missed")
    if len(bars) < min(count, square + 1) and trade["status"] in ("pending", "open"):
        if trade["status"] == "pending":
            return "gap", trade
        trade["status"] = "unresolved"
    return trade["status"], trade


def evaluate_flow(bars, spot, start, count, symbol, side, lot, identity, *, expiry,
                  strike, vix=(), previous=None, spread=SPREAD, profile=DEFAULT_PROFILE,
                  square=345, flows=None, first=FIRST, strict_chop=False):
    """Use square=345 for the historical matched panel which ends at 15:00.
    A mapping of decision minute to selection restricts entries to observed strikes.
    """
    if (symbol not in ("NIFTY", "SENSEX") or side not in ("CE", "PE")
            or type(lot) is not int or lot <= 0 or not strike or strike <= 0
            or profile not in ("balanced", "strict", "guarded")
            or expiry < datetime.fromtimestamp(start, IST).date().isoformat()):
        raise ValueError("Unsupported flow study contract")
    count = max(0, min(square + 1, count))
    bars = bars[:_prefix(bars[:count], start, option=True)]
    spot = spot[:_prefix(spot[:count], start, option=False)]
    vix = vix[:_prefix(vix[:count], start, option=False)]
    end = min(len(spot), len(bars), square - 2, LAST + 1)
    setups = dict(pullbacks(bars, spot, side, lot, identity)) if profile == "guarded" else {}
    rejected = False
    for i in range(max(FIRST, first), end):
        if flows is not None and i not in flows:
            continue
        flow = flows[i] if flows is not None else None
        signal = None
        if i in setups:
            signal = guarded_pullback(setups[i], bars, spot, i, side, identity, flow)
        if signal is None and (profile != "guarded" or flow and flow["burst"]):
            signal = trigger(bars, spot, i, symbol, side, lot, identity, expiry=expiry, vix=vix,
                             previous=previous, flow=flow, profile="strict" if profile == "guarded" else profile)
        if signal:
            # A rejected setup cannot use up the first attempt for this side.
            # Replay may contain later bars, so stop at this signal's own clock.
            if strict_chop and not chop_test(spot[i-20:i+1], side)["allow"]:
                rejected = True
                continue
            return settle(signal, bars, start, count, symbol, lot, spread, square)
    if rejected:
        return "filtered", None
    return ("gap" if min(len(spot), len(bars)) < count else "waiting"), None
