"""Receipt-time joins for the opt-in premium study. No broker polling per tile."""
from __future__ import annotations

from bisect import bisect_right
from math import isfinite, log1p

from app.instruments import INSTRUMENT_KEYS, UNDERLYING_META


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v)


def _usable(s, symbol, day):
    expiry = s.get("expiry_date")
    return (s.get("instrument") == symbol and s.get("underlying_key") == INSTRUMENT_KEYS[symbol]
            and s.get("session_date") == day and isinstance(expiry, str) and expiry >= day
            and expiry == s.get("requested_expiry_date")
            and all(number(s.get(k)) and s[k] > 0 for k in ("ts", "captured_at_ms", "received_at_ms", "spot"))
            and s["ts"] <= s["captured_at_ms"] < s["ts"] + 60_000
            and 0 <= s["received_at_ms"] - s["captured_at_ms"] <= 10_000)


class ChainBook:
    """One sorted receipt stream. A bucket timestamp alone is never eligible."""
    def __init__(self, rows, symbol, day):
        self.symbol = symbol
        self.rows = sorted((r for r in rows if _usable(r, symbol, day)), key=lambda r: r["received_at_ms"])
        self.times = [r["received_at_ms"] for r in self.rows]

    def ranked(self, stamp, side):
        n = bisect_right(self.times, stamp)
        if n < 3:
            return []
        a, b, c = self.rows[n-3:n]
        if (stamp - c["captured_at_ms"] > 90_000 or
                any(x["expiry_date"] != c["expiry_date"] or not
                    30_000 <= y["captured_at_ms"] - x["captured_at_ms"] <= 90_000
                    for x, y in ((a, b), (b, c)))):
            return []
        step = UNDERLYING_META[self.symbol]["strike_step"]
        sign = 1 if side == "CE" else -1
        key = side.lower()
        def legs(s):
            return {r["strike"]: r.get(key) for r in s["strikes"] if number(r.get("strike"))}
        older, prior = legs(a), legs(b)
        results = []
        for row in c["strikes"]:
            strike, leg = row.get("strike"), row.get(key)
            if not number(strike) or abs(strike - c["spot"]) > step * 2.5 or not leg:
                continue
            prev, first = prior.get(strike), older.get(strike)
            token = leg.get("instrument_key")
            prefix = "NSE_FO|" if self.symbol == "NIFTY" else "BSE_FO|"
            if not isinstance(token, str) or not token.startswith(prefix) or not all(
                    p and p.get("instrument_key") == token and
                    all(number(p.get(k)) and p[k] > 0 for k in ("iv", "gamma", "oi", "ltp"))
                    for p in (first, prev, leg)):
                continue
            if not all(number(leg.get(k)) for k in ("delta", "theta", "bid_price", "ask_price",
                                                    "volume", "bid_qty", "ask_qty")):
                continue
            delta = sign * leg["delta"]
            bid, ask = leg["bid_price"], leg["ask_price"]
            if not (.30 <= delta <= .80 and 0 < bid <= ask and leg["volume"] > 0 and
                    min(leg["bid_qty"], leg["ask_qty"]) > 0):
                continue
            spread = (ask - bid) / ask
            iv = leg["iv"] / prev["iv"] - 1
            oi = leg["oi"] / prev["oi"] - 1
            gamma = (leg["gamma"] - 2 * prev["gamma"] + first["gamma"]) / prev["gamma"]
            gain = leg["ltp"] - prev["ltp"]
            implied = delta * sign * (c["spot"] - b["spot"])
            # A covering proxy only. OI cannot identify which party closed.
            burst = (oi < 0 and leg["gamma"] > prev["gamma"] and gamma > 0
                     and gain > max(implied, .01 * prev["ltp"]))
            opposite = row.get("pe" if side == "CE" else "ce") or {}
            support = (number(opposite.get("prev_oi")) and number(opposite.get("oi"))
                       and opposite["oi"] > opposite["prev_oi"] > 0)
            decay = abs(leg["theta"]) / ask / 375 * 15
            veto = (spread > .008 or iv < -.08 or decay > .08
                    or implied > .01 * prev["ltp"] and gain < .2 * implied)
            score = (2 - 4 * abs(delta - .55) - spread * 100 - 3 * abs(iv)
                     + .05 * log1p(min(leg["bid_qty"], leg["ask_qty"]))
                     + .05 * log1p(leg["oi"]) + .15 * support + .2 * (oi < 0)
                     + min(.25, max(-.25, gamma)) + .5 * burst - decay)
            results.append(dict(instrument_key=token, strike=strike, option_type=side,
                                expiry=c["expiry_date"], underlying_key=c["underlying_key"], kind="option",
                                received_ms=c["received_at_ms"], score=round(score, 5),
                                depth=min(leg["bid_qty"], leg["ask_qty"]), spread=round(spread, 6),
                                delta=delta, gamma_acceleration=round(gamma, 6), oi_change=round(oi, 6),
                                iv_change=round(iv, 6), decay_15m=round(decay, 6),
                                opposing_oi_build=support, burst=burst, veto=veto))
        return sorted((r for r in results if not r["veto"]), key=lambda r: (-r["score"], r["strike"]))


async def load_book(db, symbol, day, start, cutoff, live):
    # Limit Mongo traffic to the near strikes, with a buffer for prior snapshots.
    radius = 5 * UNDERLYING_META[symbol]["strike_step"]
    floor = max(start * 1000, cutoff - 330_000) if live else start * 1000
    pipeline = [
        {"$match": {"instrument": symbol, "session_date": day,
                    "ts": {"$gte": floor, "$lte": cutoff}, "received_at_ms": {"$lte": cutoff}}},
        {"$project": {"_id": 0, "instrument": 1, "underlying_key": 1, "session_date": 1,
                      "expiry_date": 1, "requested_expiry_date": 1, "spot": 1, "ts": 1,
                      "captured_at_ms": 1, "received_at_ms": 1,
                      "strikes": {"$filter": {"input": "$strikes", "as": "leg",
                                               "cond": {"$lte": [{"$abs": {"$subtract": [
                                                   "$$leg.strike", "$spot"]}}, radius]}}}}},
    ]
    return ChainBook(await db.chain_snapshots.aggregate(pipeline).to_list(length=400), symbol, day)
