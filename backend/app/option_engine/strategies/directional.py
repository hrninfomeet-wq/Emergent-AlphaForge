"""Offline S1/S6/S2 transitions. Inputs are sealed minute prefixes, never orders."""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import date, timedelta
from fractions import Fraction
from hashlib import sha256
from math import ceil

from app.nse_calendar import is_trading_day, trading_days_in_range
from app.session_spec import OPTIONS, session_spec
from ..config import GRACE_MS, MINUTE, OPEN, SIDES, Session
from ..local_fields import checked, same_stream
from ..policy import WINDOWS
from .. import preopen_study as study, recovery_inputs, snapshot_rank
from ..terms import MissingEvidence, require, stamp
from .research import _price

SCHEMA = "astra-directional-1m-v1"


def _bars(session, rows, key, minute, cut, *, spot=False, recovered=False, local_future=False):
    """Aggregate a complete session prefix. Carry exact HLC3 numerators."""
    require(isinstance(rows, list) and len(rows) == minute - OPEN, "INCOMPLETE_PREFIX")
    volume = weighted = 0
    bars = []
    for i, row in enumerate(rows, 1):
        end = session.at(OPEN+i)
        deadline = min(end+GRACE_MS, cut)
        window = row.get("source") == "upstox-future-window-v1"
        if window:
            boundary = session.at(OPEN + ((i + 4) // 5) * 5)
            require(local_future and "history_request_ms" not in row
                    and stamp(row.get("window_ms")) == boundary <= session.at(minute)
                    and boundary <= stamp(row.get("requested_ms")) <= stamp(row["received_ms"]),
                    "INVALID_FUTURE_WINDOW")
            deadline = min(boundary + GRACE_MS, cut)
        if "history_request_ms" in row:
            require(recovered and end <= stamp(row["history_request_ms"]) <= stamp(row["received_ms"]),
                    "INVALID_RECOVERY_CLOCK")
            deadline = session.at(minute) - 1
        require(row["key"] == key and stamp(row["end_ms"]) == end and row["final"] is True
                and end <= stamp(row["received_ms"]) <= deadline, "INVALID_MINUTE")
        o, h, low, c = (row[k] for k in ("open", "high", "low", "close"))
        require(all(_price(x) for x in (o, h, low, c)) and low <= min(o, c) <= max(o, c) <= h, "INVALID_OHLC")
        if i % 5 == 1:
            first, top, bottom, baseline = o, h, low, volume
        if not spot:
            vol = row["volume"]
            quiet = row.get("quiet_i1")
            if quiet is not None:
                require(local_future and quiet in ("astra-prev-I1-v1", "astra-ws-I1-v1") and not window
                        and "history_request_ms" not in row and type(vol) is int and vol == 0
                        and (quiet != "astra-ws-I1-v1" or
                             end <= stamp(row.get("frame_ms")) <= stamp(row["received_ms"])),
                        "UNVERIFIED_QUIET_MINUTE")
            if local_future and type(vol) is int and vol == 0 and (window or "history_request_ms" in row or quiet):
                # An explicit exchange no-trade minute carries the last close only.
                # Never create a minute, estimate volume or accept a moving zero-volume bar.
                require(i > 1 and low == h == rows[i-2]["close"], "UNVERIFIED_QUIET_MINUTE")
            else:
                require(_price(vol), "UNKNOWN_VOLUME")
            volume += vol
            weighted += (h+low+c)*vol
        top, bottom = max(top, h), min(bottom, low)
        if i % 5 == 0:
            bars.append(dict(open=first, high=top, low=bottom, close=c, volume=volume-baseline,
                             weight=volume, numerator=weighted,
                             vwap=Fraction(weighted, 3*volume) if volume else None))
    if local_future:
        require(bars and bars[-1]["volume"] > 0, "NO_CURRENT_FUTURE_TRADES")
    return bars


def _ema(bars, n):
    require(len(bars) >= n, "EMA_WARMUP")
    value = Fraction(sum(b["close"] for b in bars[:n]), n)
    for bar in bars[n:]:
        value += 2*(bar["close"]-value)/(n+1)
    return value


def _identity(session, term, expiry):
    token = term["instrument_key"]
    prefix = session.study.segment + "|"
    require(term["symbol"] == session.symbol and token.startswith(prefix)
            and token[len(prefix):].isascii() and token[len(prefix):].isdigit()
            and term["expiry"] == expiry and term["contract_key"] == token+"|"+expiry,
            "CONTRACT_IDENTITY")
    return term["contract_key"]


def _fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def strike_grid(strikes):
    """Keep the full OI universe. Only isolated distant wings may have wider spacing."""
    require(len(strikes) >= 3, "INCOMPLETE_LADDER")
    gaps = [b - a for a, b in zip(strikes, strikes[1:])]
    step = min(gaps)
    first = gaps.index(step)
    last = len(gaps) - gaps[::-1].index(step)
    require(step > 0 and last - first > len(gaps) // 2
            and ((first == 0 and last == len(gaps)) or (first >= 2 and last <= len(gaps) - 2))
            and all(g == step for g in gaps[first:last])
            and all(g >= 3 * step and g % step == 0 for g in gaps[:first] + gaps[last:]),
            "INCOMPLETE_LADDER")
    return step, strikes[first], strikes[last]


def listed_wings(terms):
    """Exact single-sided outer listings. Never infer a missing counterpart in the ATM grid."""
    by_strike = {}
    for term in terms:
        side = term["side"]
        legs = by_strike.setdefault(term["strike"], {})
        require(side in SIDES and side not in legs, "AMBIGUOUS_TERM")
        legs[side] = term["contract_key"]
    if len(terms) == 2 * len(by_strike):
        return []
    _, lower, upper = strike_grid(sorted(by_strike))
    single = []
    for strike, legs in by_strike.items():
        if len(legs) == 1:
            side, key = next(iter(legs.items()))
            require((strike < lower and side == "PE") or (strike > upper and side == "CE"),
                    "INCOMPLETE_LADDER")
            single.append(key)
    return sorted(single)


class _Cut:
    def __init__(self, s, minute, expiry, frame, *, local=False):
        self.local = local
        self.s, self.minute, self.expiry, self.frame = s, minute, expiry, frame
        self.end, self.cut = s.at(minute), stamp(frame["received_ms"])
        require(s.regular and OPEN < minute <= 910 and expiry >= s.day and is_trading_day(expiry)
                and date.fromisoformat(expiry).isoformat() == expiry and frame["schema"] == SCHEMA
                and (frame["symbol"], frame["session"], frame["expiry"]) == (s.symbol, s.day, expiry)
                and stamp(frame["end_ms"]) == self.end and self.end <= self.cut <= self.end+GRACE_MS,
                "INVALID_CUT")
        master = stamp(frame["master_ms"])
        self.recovered = "recovery" in frame
        if self.recovered:
            require(local and frame["recovery"] and frame["recovery"] ==
                    recovery_inputs.summary(s, master, frame["bars"], self.end), "INVALID_RECOVERY_SCOPE")
        require(frame["chain_complete"] is True and frame["volume_mode"] == "minute_delta"
                and (0 < master <= s.at(OPEN) or self.recovered and s.at(OPEN) < master < self.end),
                "UNPROVEN_MASTER")
        self.terms, self.by_key, self.cache = {}, {}, {}
        self.step = frame["strike_step"]
        require(_price(self.step), "INVALID_STRIKE_STEP")
        for t in frame["terms"]:
            key = _identity(s, t, expiry)
            k, side = t["strike"], t["side"]
            require(_price(k) and _price(t["tick_paise"]) and side in SIDES and key not in self.by_key
                    and (k, side) not in self.terms, "AMBIGUOUS_TERM")
            self.terms[k, side] = self.by_key[key] = t
        self.strikes = sorted({k for k, _ in self.terms})
        grid = strike_grid(self.strikes)
        require(listed_wings(frame["terms"]) == frame.get("listed_wings_v1", []) and grid[0] == self.step
                and (grid[1:] == (self.strikes[0], self.strikes[-1])
                     or frame.get("listed_grid_v1") == list(grid)), "INCOMPLETE_LADDER")
        self.lower, self.upper = grid[1:]
        fut = frame["future"]
        self.fid = _identity(s, fut, fut["expiry"])
        require(self.fid not in self.by_key and fut["expiry"] >= s.day and is_trading_day(fut["expiry"])
                and fut["front"] is True, "INVALID_FUTURE")
        self.future = self.series(self.fid)
        self.spot = _bars(s, frame["bars"][s.index_key], s.index_key, minute, self.cut,
                          spot=True, recovered=self.recovered)

    def pin(self, state, old):
        # Revised past inputs must start a separate replay. Delta and OI snapshots
        # themselves are new observations, outside the static contract manifest.
        frame = self.frame
        manifest = _fingerprint([self.step, self.fid, frame["master_ms"], frame.get("prior_close"),
                                 sorted((k, side, t["contract_key"], t["tick_paise"])
                                        for (k, side), t in self.terms.items()), frame.get("cycle")])
        require(old.get("manifest", manifest) == manifest, "MANIFEST_CHANGED")
        state["manifest"] = manifest
        prefixes = {}
        for key, rows in frame["bars"].items():
            if key in old.get("prefixes", {}):
                require(_fingerprint(rows[:old["prefix_minute"]-OPEN]) == old["prefixes"][key], "PREFIX_CHANGED")
            prefixes[key] = _fingerprint(rows)
        state["prefixes"] = prefixes
        state["prefix_minute"] = self.minute

    def series(self, key):
        if key not in self.cache:
            self.cache[key] = _bars(self.s, self.frame["bars"][key], key, self.minute, self.cut,
                                    recovered=self.recovered, local_future=self.local and key == self.fid)
        return self.cache[key]

    def atm(self, close):
        require(100*self.lower <= close <= 100*self.upper, "OUTSIDE_LADDER")
        return min(self.strikes, key=lambda k: (abs(100*k-close), k))

    def term(self, strike, side):
        require((strike, side) in self.terms, "MISSING_ADJACENT_STRIKE")
        return self.terms[strike, side]

    def pair(self, strike):
        return [self.series(self.term(strike, side)["contract_key"]) for side in SIDES]


def _candidate(cut, state, term, reason, *, conviction=10000, **thesis):
    key, tick = term["contract_key"], term["tick_paise"]
    bar = cut.series(key)[-1]
    name = state["name"]
    floor = Fraction(bar["close"] * (82 if name == "S1" else 80), 100)
    structure = 0 if name == "S6" else min(bar["low"], bar["vwap"]) - 2*tick
    stop = tick*ceil(Fraction(max(floor, structure))/tick)
    require(0 < stop < bar["close"], "INVALID_STOP")
    candidate = dict(side=term["side"], contract_key=key, stop_paise=stop, conviction_bps=conviction)
    return dict(state, reason=reason, candidate=candidate,
                structural_stop_paise=max(0, tick*ceil(Fraction(structure)/tick)),
                thesis=dict(contract_key=key, side=term["side"], tick=tick, decision_ms=cut.cut, **thesis))


def _expands(ce, pe, i):
    return ce[i]["close"]+pe[i]["close"] - ce[i]["vwap"]-pe[i]["vwap"]


def pinned_straddle(cut):
    require(cut.minute >= 570, "WAIT_0930")
    # Reconstruct each pin only from spot already closed at that boundary.
    strike, anchor = cut.atm(cut.spot[2]["close"]), 570
    for i, spot in enumerate(cut.spot[3:], 4):
        if abs(spot["close"]-100*strike) > 200*cut.step:
            strike, anchor = cut.atm(spot["close"]), OPEN+5*i
    return strike, anchor


def _s1(cut, state, old):
    strike, anchor = pinned_straddle(cut)
    ce, pe = cut.pair(strike)
    pair = [cut.term(strike, side)["contract_key"] for side in SIDES]
    state.update(pair=pair, anchor=anchor, strike=strike)
    if cut.minute-anchor < 15:
        return dict(state, reason="PAIR_WARMUP")
    gap = _expands(ce, pe, -1)
    reference = ce[-1]["vwap"]+pe[-1]["vwap"]
    dc, dp = (leg[-1]["close"]-leg[-3]["close"] for leg in (ce, pe))
    if (gap <= 0 or _expands(ce, pe, -2) <= 0 or dc+dp <= 0 or
            100*gap > (20 if cut.expiry == cut.s.day else 7)*reference):
        return dict(state, reason="NO_EXPANSION")
    future = cut.future[-1]
    for side, sign, change, leg, other in (("CE", 1, dc, ce, pe), ("PE", -1, dp, pe, ce)):
        level = (max(b["high"] for b in cut.future[:3]) if sign == 1 else
                 min(b["low"] for b in cut.future[:3]))
        if not (change*100 >= 65*(abs(dc)+abs(dp)) and leg[-1]["close"] > leg[-1]["vwap"]
                and other[-1]["close"] < other[-1]["vwap"]
                and sign*(future["close"]-future["vwap"]) > 0 and sign*(future["close"]-level) > 0):
            continue
        # Freeze the straddle for detection. Trade today's ATM, then one listed ITM.
        atm = cut.atm(cut.spot[-1]["close"])
        for k in (atm, atm-sign*cut.step):
            term = cut.term(k, side)
            if cut.local:
                delta = checked(cut.s, term["contract_key"], "delta", term.get("local_delta"), cut.end)
                in_band = 0.50 <= sign*delta["value"] <= 0.60
            else:
                require(type(term.get("delta_bps")) is int and
                        cut.end-MINUTE <= stamp(term.get("delta_ms")) <= cut.end and
                        stamp(term["delta_ms"]) <= stamp(term.get("delta_received_ms")) <= cut.cut,
                        "DELTA_UNAVAILABLE")
                in_band = 5000 <= sign*term["delta_bps"] <= 6000
            if in_band:
                state["eligible"] = side
                if old.get("eligible") == side and old.get("pair") == pair:
                    return dict(state, reason="ALREADY_CONFIRMED")
                return _candidate(cut, state, term, "EXPANSION_SETUP", pair=pair)
        return dict(state, reason="DELTA_OUT_OF_BAND")
    return dict(state, reason="NO_DIRECTIONAL_CONFIRMATION")


def _extremes(bars):
    require(len(bars) >= 7, "SIX_BAR_WARMUP")
    prior = bars[-7:-1]
    return max(b["high"] for b in prior), min(b["low"] for b in prior)


def basket_keys(cut):
    basket = cut.frame["basket"]
    members = basket["keys"]
    venue = cut.s.study.segment[:3]+"_EQ|"
    if basket.get("variant") in study.CASH_VARIANTS:
        require(cut.local, "INVALID_BASKET")
        study.fixed_keys(cut.s, basket)
        require(0 < stamp(basket["membership_observed_ms"]) <= stamp(basket["published_ms"])
                and 0 < stamp(basket["actions_checked_ms"]) <= stamp(basket["published_ms"])
                <= stamp(basket["received_ms"]) <= stamp(basket["known_ms"]), "INVALID_BASKET")
        venue = "NSE_EQ|"
    else:
        require(basket["adjusted"] is True, "INVALID_BASKET")
    require(basket["symbol"] == cut.s.symbol and basket["session"] == cut.s.day
            and isinstance(basket["version"], str) and basket["version"]
            and 0 < stamp(basket["known_ms"]) <= cut.s.at(OPEN) and len(members) == len(set(members)) == 5
            and all(k.startswith(venue) and len(k) > len(venue) for k in members), "INVALID_BASKET")
    return members


def _s6(cut, state, old):
    members = basket_keys(cut)
    basket_id = [cut.frame["basket"]["version"], *sorted(members)]
    high, low = _extremes(cut.spot)
    above = highs = lows = 0
    for key in members:
        series = cut.series(key)
        h, l = _extremes(series)
        above += series[-1]["close"] > series[-1]["vwap"]
        highs += series[-1]["high"] > h
        lows += series[-1]["low"] < l
    state.update(above_vwap=above, new_highs=highs, new_lows=lows, basket=basket_id)
    spot = cut.spot[-1]
    up, down = spot["high"] > high, spot["low"] < low
    if up and down:
        return dict(state, reason="AMBIGUOUS_BREAK")
    arm = old.get("arm")
    if arm:
        side = arm["side"]
        put = side == "PE"
        if (old["basket"] != basket_id or cut.minute != old["minute"]+5 or
                (above > 2 or down if put else above < 3 or up)):
            return dict(state, reason="ARM_INVALIDATED")
        cut.pair(arm["strike"])
        term = cut.term(arm["strike"], side)
        option = cut.series(term["contract_key"])[-1]
        future = cut.future[-1]
        sign = -1 if put else 1
        if (sign*(spot["close"]-arm["level"]) > 0 and option["close"] > option["vwap"]
                and sign*(future["close"]-future["vwap"]) < 0 and sign*(arm["target"]-spot["close"]) > 0):
            return _candidate(cut, state, term, "FAILED_BREAK_SETUP", wick=arm["wick"], target=arm["target"])
        if cut.minute-arm["minute"] < 10:
            return dict(state, reason="WAIT_SNAPBACK", arm=arm)
        return dict(state, reason="ARM_EXPIRED")
    if (up and above <= 2 and highs <= 1) or (down and above >= 3 and lows <= 1):
        strike = cut.atm(spot["close"])
        cut.pair(strike)
        return dict(state, reason="ARMED", arm=dict(minute=cut.minute, side="PE" if up else "CE",
                    level=high if up else low, target=low if up else high, strike=strike,
                    wick=spot["high" if up else "low"]))
    return dict(state, reason="NO_DIVERGENCE")


def _cycle(cut):
    cycle = cut.frame["cycle"]
    start = cycle["previous_expiry"]
    require(cycle["expiry"] == cut.expiry and is_trading_day(start) and start < cut.s.day
            and 0 < stamp(cycle["known_ms"]) <= cut.s.at(OPEN), "ANCHOR_INCOMPLETE")
    days = trading_days_in_range((date.fromisoformat(start)+timedelta(days=1)).isoformat(), cut.s.day)
    require(days and days[0] == cycle["anchor"] and days[-1] == cut.s.day
            and sorted(cycle["history"]) == days[:-1], "ANCHOR_INCOMPLETE")
    return days


def _reclaim(cut, key, days, tick):
    return reclaim_reference(cut, key, days, tick)[0]


def reclaim_reference(cut, key, days, tick):
    """Closed-bar trigger and exact reference shared with the read-only preview."""
    # The anchor and first-bounce history belong to this dated token alone.
    weighted = volume = 0
    touched = False
    for day in days:
        if day == cut.s.day:
            session_bars = cut.series(key)
        else:
            spec = session_spec(day, OPTIONS, index_expiry=cut.expiry)
            rows = cut.frame["cycle"]["history"][day].get(key)
            require(rows and spec.open_min == OPEN and spec.expected_candles == spec.close_min - OPEN
                    and spec.expected_candles % 5 == 0, "ANCHOR_INCOMPLETE")
            if cut.frame["cycle"].get("variant") == study.CYCLE:
                session_bars = study.prior_bars(cut, day, rows, key=key)
            else:
                session_bars = _bars(Session(cut.s.symbol, day), rows, key, spec.close_min, cut.cut)
        previous = None
        final = None
        for bar in session_bars:
            if bar is None:
                previous = None
                continue
            final = bar
            weekly = Fraction(weighted + bar["numerator"], 3*(volume + bar["weight"]))
            above = bar["close"] > max(weekly, bar["vwap"])
            cross = previous is False and above
            bounce = (previous is True and above and not touched and bar["vwap"] > weekly
                      and bar["low"] <= bar["vwap"]+tick)
            touched |= bounce
            previous = above
        weighted += final["numerator"]
        volume += final["weight"]
    signal = "CROSS" if cross else "FIRST_BOUNCE" if bounce else None
    return signal, max(weekly, bar["vwap"]), touched, weekly


def _oi(cut, key, prior=False):
    """Keep provider time and independently versioned receipt-time research separate."""
    rows = cut.frame.get("oi", {}).get("prior" if prior else "current", {})
    row = rows.get(key)
    end = cut.end - (15*MINUTE if prior else 0)
    require(row and row.get("contract_key") == key and _price(row.get("value")), "OI_MISSING")
    if cut.local:
        checked(cut.s, key, "oi", row, end)
        if prior:
            current = cut.frame["oi"]["current"][key]
            same_stream(current, row)
            require(current["first_ms"] == row["first_ms"], "LOCAL_FEED_GAP")
        return row["value"]
    updated, received = stamp(row.get("updated_ms")), stamp(row.get("received_ms"))
    require(end-4*MINUTE <= updated <= end and updated <= received <= min(cut.cut, end+GRACE_MS), "OI_STALE")
    return row["value"]


def _change(cut, key):
    current, prior = _oi(cut, key), _oi(cut, key, True)
    return Fraction(current-prior, prior)


def _s2(cut, state):
    days = _cycle(cut)
    state.update(anchor=days[0])
    require(len(days) > 1 or cut.minute >= 630, "FIRST_CYCLE_MORNING")
    require(len(cut.future) >= 21, "VOLUME_WARMUP")
    alignment = cut.future[-1]["close"]-_ema(cut.future, 20)
    if not alignment:
        return dict(state, reason="FUTURE_UNALIGNED")
    side, opposite, sign = ("CE", "PE", 1) if alignment > 0 else ("PE", "CE", -1)
    atm = cut.atm(cut.spot[-1]["close"])
    cut.pair(atm)
    keys = [t["contract_key"] for (k, typ), t in cut.terms.items() if typ == side]
    if cut.frame["cycle"].get("variant") == study.CYCLE:
        require(cut.local, "INVALID_FROZEN_HISTORY")
        rank = cut.frame["oi"].get("ranking")
        values = snapshot_rank.values(cut.s, cut.expiry, cut.end, cut.cut, cut.frame["terms"], rank)
        # A quoted zero is real ranking evidence, never a positive comparison or a trade.
        ranking = sorted((k for k in keys if values[k]), key=lambda k: (-values[k], k))
        require(len(ranking) >= 3, "INSUFFICIENT_RANK_OI")
    else:
        ranking = sorted(keys, key=lambda key: (-_oi(cut, key), key))
    state["top_three"] = ranking[:3]
    watch = []
    for offset in (0, sign*cut.step):
        term, reverse = cut.term(atm+offset, side), cut.term(atm-offset, opposite)
        key = term["contract_key"]
        bars = cut.series(key)
        cut.series(reverse["contract_key"])
        signal = _reclaim(cut, key, days, term["tick_paise"])
        watch.append((term, reverse, bars, signal))
    reason = "NO_RECLAIM"
    for term, reverse, bars, signal in watch:
        if not signal:
            continue
        key = term["contract_key"]
        last = bars[-1]
        if key not in state["top_three"]:
            reason = "OUTSIDE_TOP_THREE"
        elif 40*last["volume"] < 3*sum(bar["volume"] for bar in bars[-21:-1]):
            reason = "WEAK_VOLUME"
        elif (last["close"] <= last["open"] or last["high"] <= last["low"]
              or 100*(last["close"]-last["low"]) < 65*(last["high"]-last["low"])):
            reason = "WEAK_CANDLE"
        elif _change(cut, key) > Fraction(-3, 100):
            reason = "INSUFFICIENT_OI_DROP"
        else:
            try:
                boosted = _change(cut, reverse["contract_key"]) >= Fraction(4, 100)
            except MissingEvidence:
                boosted = False
            state.update(trigger=signal, rank=ranking.index(key)+1, opposite_boost=boosted)
            return _candidate(cut, state, term, "SQUEEZE_SETUP", conviction=10000 if boosted else 7500)
    return dict(state, reason=reason)


def _manage(cut, state, position):
    """Hints only. The owner confirms fills and applies real-time premium protection."""
    thesis = state.get("thesis")
    key = position["contract_key"]
    entry, stop = position["entry_paise"], position["stop_paise"]
    filled = stamp(position["filled_ms"])
    require(thesis and key == thesis["contract_key"] and key in cut.by_key and
            _price(entry) and _price(stop) and stop < entry and thesis["decision_ms"] < filled < cut.end
            and type(position["partial_filled"]) is bool, "POSITION_MISMATCH")
    partial, tick = position["partial_filled"], thesis["tick"]
    state.update(reason="TRACKING_POSITION")
    name = state["name"]
    if name == "S6":
        put = thesis["side"] == "PE"
        close = cut.spot[-1]["close"]
        buffer = 500 if cut.s.symbol == "NIFTY" else 1500
        if (close-thesis["wick"] if put else thesis["wick"]-close) > buffer:
            return dict(state, exit_reason="TRAP_WICK_BREACHED")
        if partial and (close <= thesis["target"] if put else close >= thesis["target"]):
            return dict(state, exit_reason="OPPOSITE_RANGE_REACHED")
        last, previous = cut.future[-1], cut.future[-2]
        level = previous["vwap"]
        crossed = (last["low"] <= level < previous["close"] if put else
                   last["high"] >= level > previous["close"])
        if not partial and filled <= cut.end-5*MINUTE and crossed:
            state["partial_bps"] = 5000
        return state

    bars = cut.series(key)
    if name == "S1":
        ce, pe = [cut.series(k) for k in thesis["pair"]]
        if filled < cut.end-5*MINUTE and all(_expands(ce, pe, j) < 0 for j in (-2, -1)):
            return dict(state, exit_reason="STRADDLE_BELOW_VWAP")
        if partial:
            trail = entry+2*tick
            if len(bars) >= 9:
                trail = max(trail, ceil(max(_ema(bars, 9), bars[-1]["vwap"])/tick)*tick-tick)
            state["trail_paise"] = trail
    else:
        try:
            if _change(cut, key) >= Fraction(5, 100):
                return dict(state, exit_reason="OI_REVERSAL")
        except MissingEvidence:
            state["reason"] = "OI_EXIT_UNAVAILABLE"
        if partial:
            pivot = next((bars[i]["low"] for i in range(len(bars)-3, 1, -1) if all(
                bars[i]["low"] < bars[j]["low"] for j in (i-2, i-1, i+1, i+2))), 0)
            state["trail_paise"] = max(entry, pivot-tick)
    bid_ms, bid = stamp(position.get("bid_ms")), position.get("bid_paise")
    if (not partial and _price(bid) and max(filled, cut.end) <= bid_ms <= cut.cut
            and 10*(bid-entry) >= (12 if name == "S1" else 15)*(entry-stop)):
        state["partial_bps"] = 5000
    return state


def evaluate(name, session, minute, expiry, frame, previous, *, local=False):
    """Return a fresh JSON transition. Never repeat an instruction on skipped boundaries."""
    scope = [name, session.symbol, session.day, expiry]
    prior = previous.get("scope") if isinstance(previous, dict) else None
    old = deepcopy(previous) if isinstance(prior, list) and prior[:3] == scope[:3] else {}
    for transient in ("candidate", "trail_paise", "partial_bps", "exit_reason", "structural_stop_paise"):
        old.pop(transient, None)
    state = dict(name=name, scope=scope, minute=minute)
    for key in ("thesis", "manifest", "prefixes", "prefix_minute"):
        if key in old:
            state[key] = old[key]
    try:
        require(name in ("S1", "S2", "S6") and type(minute) is int, "UNKNOWN_STRATEGY_OR_CLOCK")
        if old and prior != scope:
            old.pop("arm", None)
            return dict(old, reason="PINNED_EXPIRY_CHANGED")
        if minute <= old.get("minute", -1):
            return dict(old, reason="DUPLICATE_OR_OLD_CUT")
        if minute % 5:
            return dict(old, reason="AWAITING_5M")
        if not frame:
            raise MissingEvidence("MISSING_DIRECTIONAL_FRAME")
        cut = _Cut(session, minute, expiry, frame, local=local)
        require(name == "S1" or frame["master_ms"] <= session.at(OPEN), "MISSING_PREOPEN_CONTEXT")
        state.update(future=cut.fid, received_ms=cut.cut)
        cut.pin(state, old)
        if frame.get("position") is not None:
            return _manage(cut, state, frame["position"])
        if name == "S1" and minute == 570:
            return _s1(cut, state, old)
        start, end = WINDOWS[name]
        # The portfolio policy applies adaptive midday and portfolio-wide vetoes.
        require(start <= minute < end, "WINDOW_BLOCKED")
        if name == "S1":
            if minute < 615:
                prior = frame.get("prior_close")
                require(_price(prior) and 10000*abs(cut.spot[0]["open"]-prior) <= 75*prior, "OPENING_GAP")
            return _s1(cut, state, old)
        if name == "S6":
            return _s6(cut, state, old)
        return _s2(cut, state)
    except MissingEvidence as exc:
        reason = str(exc)
    except (AttributeError, KeyError, TypeError, ValueError, IndexError, OverflowError):
        reason = "INVALID_DIRECTIONAL_FRAME"
    return dict(state, reason=reason)
