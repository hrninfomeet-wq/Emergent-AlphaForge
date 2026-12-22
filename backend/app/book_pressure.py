"""Deterministic top-of-book pressure study. No orders, account state or network.
All clock gates use provider frames (received_ts) and local receipts (ingest_ts).
ts is a last-trade time and cannot certify a bid or offer.
"""
from __future__ import annotations

from math import isfinite
from itertools import groupby
from statistics import median

from app.premium_chart import cost, tick

VERSION = "book-pressure-1"
SYMBOLS = {"NIFTY": ("NSE_INDEX|Nifty 50", 50), "SENSEX": ("BSE_INDEX|SENSEX", 100)}
STEP_MS = 5000
MAX_GAP = 5000
MAX_AGE = 2500
WAIT = 2000
HOLD = 240_000
COOLDOWN = 180_000
MAX_DAILY = 4
DAY_STOP = 1500


def positive(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x) and x > 0


def book(r):
    bid, ask, bq, aq = (r.get("best_"+name) for name in
                        ("bid_price", "ask_price", "bid_quantity", "ask_quantity"))
    if not all(positive(a) for a in (bid, ask, bq, aq)) or bid >= ask:
        return None
    return bid, ask, bq, aq


def frame(r, now):
    at, seen = r.get("received_ts"), r.get("ingest_ts")
    return (r.get("source") == "upstox_ws_v3" and not r.get("initial_snapshot")
            and bool(r.get("stream_connection")) and isinstance(at, int) and isinstance(seen, int)
            and 0 < at <= seen <= now and seen-at <= MAX_AGE)


def advance(row, ticks, now_ms):
    """One sampled lot, never reuse a pre-decision quote as an entry.
    An interruption makes an unknown outcome terminal. Never resample a lost exit.
    """
    out = row.copy()
    if out["state"] not in ("pending", "open"):
        return out

    def finish(state, reason, timestamp):
        return dict(out, state=state, reason=reason, ended_ms=timestamp)

    key = out["contract"]["instrument_key"]
    incoming = [r for r in ticks if r.get("instrument_key") == key and
                isinstance(r.get("ingest_ts"), int) and out["last_ms"] < r["ingest_ts"] <= now_ms]
    incoming.sort(key=lambda r: r["ingest_ts"])
    for seen, group in groupby(incoming, key=lambda r: r["ingest_ts"]):
        raw = next(group)
        if seen - out["last_ms"] > MAX_GAP:
            return finish("unknown", "quote_gap", seen)
        if raw.get("stream_connection") != row["connection"] or raw.get("initial_snapshot"):
            return finish("unknown", "reconnect", seen)
        if not frame(raw, now_ms) or not book(raw):
            return finish("unknown", "invalid_quote", seen)
        at = raw["received_ts"]
        if any(not frame(r, now_ms) or r.get("received_ts") != at or book(r) != book(raw)
               or r.get("stream_connection") != out["connection"] for r in group):
            return finish("unknown", "ambiguous_quote", seen)
        if at-out.get("last_frame_ms",out.get("frame_ms",out["last_ms"])) > MAX_GAP:
            return finish("unknown", "provider_gap", seen)
        if at < out.get("last_frame_ms", 0):
            return finish("unknown", "out_of_order", seen)
        if at == out.get("last_frame_ms"):
            if list(book(raw)) != out.get("last_book"):
                return finish("unknown", "ambiguous_quote", seen)
            continue
        bid, ask, bq, aq = book(raw)
        out.update(last_ms=seen, last_frame_ms=at, last_book=[bid, ask, bq, aq])
        if out["state"] == "pending":
            if at < out["entry_after_ms"]:
                if bid <= out["stop"] or bid >= out["target2"]:
                    return finish("missed", "invalidated", seen)
                continue
            if seen > out["entry_after_ms"] + MAX_GAP:
                return finish("unknown", "entry_gap", seen)
            if ask > out["limit"] or bid <= out["stop"] or bid >= out["target2"]:
                return finish("missed", "limit", seen)
            if aq < out["lot"]:
                return finish("unknown", "ask_depth", seen)
            out.update(state="open", buy=ask, bought_ms=seen, buy_frame_ms=at,
                       buy_size=aq, entry_bid=bid, deadline_ms=seen+HOLD,
                       stop=tick(ask-out["risk"]), target1=tick(ask+out["risk"], True),
                       target2=tick(ask+1.8*out["risk"], True), target1_hit=False)
            continue
        if bid >= out["target1"] and bq >= out["lot"]:
            out["target1_hit"] = True
        reason = ("stop" if bid <= out["stop"] else "target" if bid >= out["target2"]
                  else "time" if at >= out["deadline_ms"] else None)
        if reason:
            if bq < out["lot"]:
                return finish("unknown", "bid_depth", seen)
            sell = min(out["target2"], bid) if reason == "target" else bid
            fees = cost(out["symbol"], out["buy"], sell, out["lot"], seen)
            out.update(sell=sell, sell_frame_ms=at, sell_size=bq, exit_bid=bid, fees=fees,
                       net=round((sell-out["buy"])*out["lot"]-fees, 2))
            return finish("closed", reason, seen)
    if now_ms-out["last_ms"] > MAX_GAP:
        return finish("unknown", "quote_gap", now_ms)
    if out["state"] == "pending" and now_ms > out["entry_after_ms"]+MAX_GAP:
        return finish("unknown", "entry_gap", now_ms)
    return out


def window(rows, key, cutoff, connection=None, *, spot=False):
    """Trailing 30 s and the last frame at or before its left boundary."""
    start = cutoff-30_000
    frames = sorted((r for r in rows if r.get("instrument_key") == key and
                     isinstance(r.get("ingest_ts"), int) and start-MAX_GAP <= r["ingest_ts"] <= cutoff),
                    key=lambda r: r["ingest_ts"])
    before = [i for i, r in enumerate(frames) if r["ingest_ts"] <= start]
    if not before or not frame(frames[-1], cutoff) or cutoff-frames[-1]["received_ts"] > MAX_AGE:
        return []
    frames = frames[before[-1]:]
    connection = connection or frames[-1].get("stream_connection")
    prev = None
    for r in frames:
        if (not frame(r, cutoff) or r["stream_connection"] != connection
                or not (positive(r.get("last_price")) if spot else book(r))):
            return []
        if prev and (r["received_ts"] <= prev["received_ts"]
                     or not 0 < r["ingest_ts"]-prev["ingest_ts"] <= MAX_GAP
                     or r["received_ts"]-prev["received_ts"] > MAX_GAP):
            return []
        prev = r
    return frames if len(frames) >= 12 else []


def asof(rows, stamp):
    return next(r for r in reversed(rows) if r["ingest_ts"] <= stamp)


def imbalance(rows):
    """Signed best-queue changes, normalized by contributing quantities.
    A higher bid adds demand. A higher ask removes supply. No trade-side inference.
    """
    signed, volume = 0., 0.
    for prev, curr in zip(rows, rows[1:]):
        b, a, q, u = book(prev)
        nb, na, nq, nu = book(curr)
        plus = (nq if nb >= b else 0) + (u if na >= a else 0)
        minus = (q if nb <= b else 0) + (nu if na <= a else 0)
        signed += plus-minus
        volume += plus+minus
    return signed/volume if volume else 0.


def depth(r):
    levels = (r.get("market_depth") or [])[:5]
    if len(levels) < 3 or any(not positive(q.get(k)) for q in levels for k in ("bid_quantity","ask_quantity")):
        return None
    b = sum(level["bid_quantity"]/(j+1) for j, level in enumerate(levels))
    a = sum(level["ask_quantity"]/(j+1) for j, level in enumerate(levels))
    return (b-a)/(b+a)


def assess(symbol, spot, legs, terms, cutoff):
    """Both option windows refer to the same dated ATM strike, selected from spot."""
    if not spot:
        return {"reason": "spot_gap"}
    key, step = SYMBOLS[symbol]
    latest = spot[-1]
    px = latest["last_price"]
    strike = int(px/step+.5)*step
    base = asof(spot, cutoff-20_000)["last_price"]
    move = 10000*(px/base-1)
    side, opp, sign = ("CE","PE",1) if move > 0 else ("PE","CE",-1)
    state = dict(spot=px, strike=strike, side=side, move_bp=round(move, 3),
                 spot_ms=latest["ingest_ts"])

    def wait(reason):
        return dict(state, reason=reason)

    if any(not legs.get(s) or not terms.get(s) for s in (side,opp)):
        return wait("pair_gap")
    own, other = legs[side], legs[opp]
    contract = terms[side]
    lot = contract["lot_size"]
    if any(terms[s]["strike"] != strike or terms[s]["underlying_key"] != key or terms[s]["option_type"] != s
           or terms[s]["expiry"] != contract["expiry"] or terms[s]["lot_size"] != lot
           or legs[s][-1]["instrument_key"] != terms[s]["instrument_key"]
           or legs[s][-1]["stream_connection"] != latest["stream_connection"] for s in (side,opp)):
        return wait("contract_mismatch")
    stamps = [rs[-1]["received_ts"] for rs in (own, other, spot)]
    if max(stamps)-min(stamps) > 1500:
        return wait("out_of_sync")
    bid, ask, bq, aq = book(own[-1])
    pb, pa, pq, pu = book(other[-1])
    spread = ask-bid
    current = [r for r in own if r["ingest_ts"] >= cutoff-10000]
    pressure = imbalance(current)
    opposing = imbalance([r for r in other if r["ingest_ts"] >= cutoff-10000])
    depth_values = [d for r in current if (d:=depth(r)) is not None]
    prior = asof(own, cutoff-20_000)
    old_ask = book(prior)[1]
    last_bids = [book(asof(own,cutoff-ms))[0] for ms in (0,2000,4000)]
    traded = [r.get("volume_traded_today") for r in (prior, own[-1])]
    state.update(bid=bid, ask=ask, spread_bp=round(10000*spread/ask,2),
                 pressure=round(pressure,4), opposing=round(opposing,4), instrument_key=contract["instrument_key"],
                 option_ms=own[-1]["ingest_ts"], opposite_ms=other[-1]["ingest_ts"], old_ask=old_ask,
                 depth=round(median(depth_values),4) if depth_values else None,
                 volume_lots=round((traded[1]-traded[0])/lot,1) if all(positive(v) for v in traded) else None)
    if (min(bq,aq,pq,pu) < lot or spread/ask > .0045 or (pa-pb)/pa > .006 or
            not 1000 <= ask*lot <= 40000):
        return wait("liquidity")
    if state["volume_lots"] is None or state["volume_lots"] < 40 or len(depth_values) < 5:
        return wait("participation")
    # Suppress oscillation measured from five-second spot observations.
    path = [asof(spot,cutoff-ms)["last_price"] for ms in range(20000,-1,-5000)]
    distance = sum(abs(y-x) for x,y in zip(path,path[1:]))
    if abs(move) < 1.5 or abs(px-base) < .58*distance or sign*(px-path[-3]) <= 0:
        return wait("sideways")
    if min(last_bids) <= old_ask or bid-old_ask < max(spread,.0025*ask) or bid < last_bids[-1]:
        return wait("bid_not_holding")
    if pa >= book(asof(other,cutoff-20000))[0]:
        return wait("opposite_not_fading")
    if pressure < .10 or pressure-opposing < .18 or median(depth_values) < -.15:
        return wait("weak_pressure")
    prices = [book(r)[0] for r in own]
    charges = cost(symbol,ask,bid,lot,cutoff)/lot
    risk = tick(max(ask*.015, (max(prices)-min(prices))*.9, 3*(spread+charges)), True)
    if risk*lot > 1200 or risk > .08*ask:
        return wait("risk")
    limit = tick(ask+min(spread,ask*.0025))
    return dict(state, reason="signal", contract=contract, risk=risk, limit=limit,
                stop=tick(ask-risk), target1=tick(ask+risk,True), target2=tick(ask+1.8*risk,True),
                lot=lot, connection=latest["stream_connection"], frame_ms=own[-1]["received_ts"],
                bid_qty=bq, ask_qty=aq, recent_bids=last_bids, opposite_ask=pa,
                opposite_key=terms[opp]["instrument_key"], opposite_bid_before=book(asof(other,cutoff-20000))[0])


def permitted(rows, now):
    if any(r["state"]=="unknown" for r in rows):
        return "unknown_lock"
    if any(r["state"] in ("pending","open") for r in rows):
        return "in_trade"
    if len(rows)>=MAX_DAILY or sum(r.get("net",0) for r in rows) <= -DAY_STOP:
        return "daily_lock"
    if rows and now-max(r["ended_ms"] for r in rows) < COOLDOWN:
        return "cooldown"
    return None
