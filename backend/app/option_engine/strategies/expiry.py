"""Offline expiry research. Each call consumes one immutable IST minute boundary."""
from __future__ import annotations

from app.session_spec import OPTIONS, session_spec

from ..config import GRACE_MS, MINUTE, OPEN, SIDES
from ..expiry_greeks import YEAR_SECONDS, rank
from ..local_fields import BOOK_MARGIN_MS, GRACE, checked, same_stream
from ..recovery_inputs import SOURCE as HISTORY_SOURCE
from ..terms import MissingEvidence, require, stamp

START = 14 * 60
FILTER = START - 5
STOP = {"S3": 15 * 60, "S4": 14 * 60 + 50}
BANDS = {
    "NIFTY": {"S3": (1000, 2000), "S4": (300, 1000)},
    "SENSEX": {"S3": (2500, 5000), "S4": (800, 2500)},
}
BUFFER = {"NIFTY": 150, "SENSEX": 300}
MAX_TERMS = 4096
MAX_HOLD_EVENTS = 512


def _positive(*values):
    return all(isinstance(v, int) and not isinstance(v, bool) and 0 < v < 10**12 for v in values)


def _opening(s, name, row, cut):
    end, arm = s.at(FILTER), s.at(START)
    require(row["start_ms"] == s.at(OPEN) and row["end_ms"] == end
            and row["minutes"] == FILTER - OPEN and row["complete"] is True
            and end <= stamp(row["received_ms"]) <= end + GRACE_MS
            and row["pre_end_ms"] == arm
            and arm <= stamp(row["pre_received_ms"]) <= min(cut, arm + GRACE_MS),
            "INCOMPLETE_OPENING")
    o, h, low, close, pre = (row[k] for k in
                            ("open_paise", "high_paise", "low_paise", "close_paise", "pre_close_paise"))
    require(_positive(o, h, low, close, pre) and low <= min(o, close) <= max(o, close) <= h,
            "INVALID_OPENING")
    limit = 90 if s.symbol == "NIFTY" else 100
    require((h - low) * 10000 <= limit * o, "RANGE_VETO")
    move = 120 if name == "S3" else 100
    require(max(abs(close - o), abs(pre - o)) * 10000 <= move * o, "PRE_MOVE_VETO")
    require(_positive(row["vix_bps"]) and row["vix_bps"] <= 1550
            and end - 5000 <= stamp(row["vix_ms"]) <= row["received_ms"], "OPENING_VIX_VETO")
    return {k: row[k] for k in ("open_paise", "high_paise", "low_paise", "close_paise",
                                "pre_close_paise", "received_ms", "pre_received_ms", "vix_bps", "vix_ms")}


def _master(s, frame, end):
    terms = frame["terms"]
    require(frame["universe_complete"] is True and isinstance(terms, list)
            and 2 <= len(terms) <= MAX_TERMS and s.at(0) <= stamp(frame["master_ms"]) <= end,
            "INCOMPLETE_EXPIRY_MASTER")
    keys, ladder = {}, {}
    for raw in terms:
        key, cid = raw["instrument_key"], raw["contract_key"]
        side, strike = raw["side"], raw["strike_paise"]
        require(isinstance(key, str) and key.startswith(s.study.segment + "|") and len(key) <= 100
                and key.isascii() and key.split("|", 1)[1].isdigit() and cid == key + "|" + s.day
                and side in SIDES and _positive(strike, raw["tick_paise"], raw["lot_size"]),
                "INVALID_DATED_TERM")
        require(raw.get("expiry", s.day) == raw.get("expiry_date", s.day) == s.day
                and raw.get("underlying", s.symbol) == s.symbol, "INVALID_DATED_TERM")
        require(cid not in keys and (side, strike) not in ladder, "AMBIGUOUS_DATED_TERM")
        term = {k: raw[k] for k in ("instrument_key", "contract_key", "side", "strike_paise",
                                    "tick_paise", "lot_size")}
        keys[cid] = ladder[side, strike] = term
    return keys, ladder


def _book(term, row, cut, max_age=1000):
    require(row and row.get("contract_key", term["contract_key"]) == term["contract_key"],
            "MISSING_OR_MISMATCHED_BOOK")
    bid, ask = row["bid_paise"], row["ask_paise"]
    require(_positive(bid, ask, row["bid_qty"], row["ask_qty"])
            and bid <= ask and bid % term["tick_paise"] == ask % term["tick_paise"] == 0
            and min(row["bid_qty"], row["ask_qty"]) >= term["lot_size"]
            and (ask - bid) * 200 <= (ask + bid) * 3, "UNUSABLE_BOOK")
    require(cut - max_age <= stamp(row["quote_ms"]) <= stamp(row["received_ms"]) <= cut,
            "STALE_BOOK")
    return row


def _scan(name, s, frame, keys, cut, max_age=1000):
    spot = frame["spot_paise"]
    lower, upper = BANDS[s.symbol][name]
    selected = {}
    for side in SIDES:
        sign = 1 if side == "CE" else -1
        options = [t for t in keys.values() if t["side"] == side and sign * (t["strike_paise"] - spot) > 0]
        for term in sorted(options, key=lambda t: abs(t["strike_paise"] - spot)):
            row = frame["books"].get(term["contract_key"])
            require(row, "INCOMPLETE_SCAN")
            book = _book(term, row, cut, max_age)
            if 2 * lower <= book["bid_paise"] + book["ask_paise"] <= 2 * upper:
                selected[side] = term
                break
        require(side in selected, "NO_OTM_PAIR_IN_BAND")
    return selected


def _observe(term, row, end, cut, old):
    require(row and row.get("contract_key", term["contract_key"]) == term["contract_key"]
            and row["end_ms"] == end and row["start_ms"] == end - MINUTE and row["final"] is True
            and end <= stamp(row["received_ms"]) <= cut, "INCOMPLETE_OPTION_MINUTE")
    o, high, low, close, vol = (row[k] for k in ("open_paise", "high_paise", "low_paise",
                                               "close_paise", "volume"))
    require(_positive(o, high, low, close, vol)
            and low <= min(o, close) <= max(o, close) <= high
            and all(v % term["tick_paise"] == 0 for v in (o, high, low, close)),
            "INVALID_TRADED_BAR")
    bars = old.get("bars", [])
    last = dict(end_ms=end, received_ms=row["received_ms"], high=high, low=low, close=close, volume=vol)
    window = [*bars[-4:], last]
    pivots = old.get("pivots", [])
    if len(window) == 5:
        center = window[2]
        others = window[:2] + window[3:]
        higher = all(center["high"] > b["high"] for b in others)
        lower = all(center["low"] < b["low"] for b in others)
        if higher and lower:
            pivots = []  # Neither intrabar order is knowable.
        elif higher or lower:
            kind = "high" if higher else "low"
            pivots = [*pivots[-3:], dict(kind=kind, price=center[kind], pivot_ms=center["end_ms"],
                                          confirmed_ms=end, available_ms=row["received_ms"])]
    ema = old.get("ema5")
    if ema is not None:
        ema += (close - ema) / 3
    elif len(window) == 5:
        ema = sum(b["close"] for b in window) / 5
    prior_vol = sum(b["volume"] for b in bars) if len(bars) == 20 else None
    climax = old.get("climax_ms")
    if prior_vol and vol * 20 >= 3 * prior_vol:
        climax = end
    return dict(bars=[*bars[-19:], last], prior_volume=prior_vol, pivots=pivots,
                low=min(old.get("low", low), low), ema5=ema, climax_ms=climax)


def _structure(old):
    pivots = old.get("pivots", [])
    if [p["kind"] for p in pivots] != ["high", "low", "high", "low"]:
        return None
    h2, l2, h1, l1 = [p["price"] for p in pivots]
    return (h2, l1) if h2 > h1 and l2 > l1 else None


def _opposite(history):
    bars = history["bars"]
    return ((len(bars) >= 6 and bars[-1]["low"] < min(b["low"] for b in bars[-6:-1]))
            or (len(bars) >= 4 and 100 * bars[-1]["close"] <= 85 * bars[-4]["close"]))


def _held(term, feed, threshold, known, cut, book):
    """A fresh crossing and an uninterrupted observed suffix in both clock domains."""
    require(feed and feed["complete"] is True and isinstance(feed["connection"], str)
            and feed["connection"] and type(feed["drops"]) is int and feed["drops"] == 0
            and feed["through_ms"] == cut and isinstance(feed["events"], list)
            and 2 <= len(feed["events"]) <= MAX_HOLD_EVENTS, "BID_TAPE_INCOMPLETE")
    prev = start = None
    for event in feed["events"]:
        q, r = stamp(event["quote_ms"]), stamp(event["received_ms"])
        require(known <= q <= r <= cut and event["connection"] == feed["connection"]
                and event["snapshot"] is False and _positive(event["sequence"]), "BID_TAPE_INVALID")
        _book(term, event, r)
        if prev:
            require(event["sequence"] == prev["sequence"] + 1
                    and 0 < r - prev["received_ms"] <= 500 and 0 < q - prev["quote_ms"] <= 500,
                    "BID_TAPE_GAP")
        if event["bid_paise"] < threshold:
            start = None
        elif prev and prev["bid_paise"] < threshold:
            start = event
        prev = event
    require(prev["received_ms"] == cut and all(prev[k] == book[k] for k in
            ("quote_ms", "received_ms", "bid_paise", "ask_paise", "bid_qty", "ask_qty")),
            "BID_TAPE_STALE")
    return bool(start and cut - start["received_ms"] >= 2000
                and prev["quote_ms"] - start["quote_ms"] >= 2000)


def _candidate(term, book, fraction, structural=0):
    tick, ask = term["tick_paise"], book["ask_paise"]
    raw = max(ask * fraction, structural * 100)
    stop = (raw + 100 * tick - 1) // (100 * tick) * tick
    require(0 < stop < ask, "INVALID_STOP")
    return dict(side=term["side"], contract_key=term["contract_key"], stop_paise=stop,
                conviction_bps=10000)


def _s3(s, frame, old, state):
    signals = []
    histories = state["history"]
    known = max(h["bars"][-1]["received_ms"] for h in histories.values())
    for side, other in (("CE", "PE"), ("PE", "CE")):
        prior = old["history"][side]
        structure = _structure(prior)
        if structure is None or not _opposite(histories[other]):
            continue
        high, low = structure
        term, history = state["pair"][side], histories[side]
        cid = term["contract_key"]
        book = frame["books"][cid]
        bar = history["bars"][-1]
        if state["variant"] == "close":
            volume = history["prior_volume"]
            trigger = (volume and prior["bars"][-1]["close"] <= high < bar["close"]
                       and 20 * bar["volume"] >= 2 * volume)
        else:
            trigger = _held(term, frame.get("tape", {}).get(cid), high + BUFFER[s.symbol],
                            known, frame["received_ms"], book)
        if trigger:
            signals.append((_candidate(term, book, 65, low - 100), low - 100))
    require(len(signals) <= 1, "AMBIGUOUS_EXPIRY_BREAK")
    if not signals:
        return dict(state, reason="NO_CONFIRMED_RECLAIM")
    candidate, swing = signals[0]
    return dict(state, reason="BID_HOLD" if state["variant"] == "bid" else "VOLUME_CLOSE",
                candidate=candidate, swing_stop_paise=swing)


def _s4(s, frame, ladder, old, state, *, local=False, max_age=1000):
    cut = frame["received_ms"]
    spot = frame["spot_paise"]
    strike = min({k for _, k in ladder}, key=lambda k: (abs(k - spot), k))
    require(all((side, strike) in ladder for side in SIDES), "UNPAIRED_ATM")
    atm, legs, times, observations = {}, {}, {}, {}
    for side, term in state["pair"].items():
        atm_term = ladder[side, strike]
        atm[side] = atm_term, _book(atm_term, frame["books"].get(atm_term["contract_key"]), cut, max_age)
        book = frame["books"][term["contract_key"]]
        if local:
            key = term["contract_key"]
            row = checked(s, key, "oi", frame.get("local_oi", {}).get(key), cut)
            require(row["value"] == book["oi"] and row["seen_ms"] == book["received_ms"]
                    and row["frame_ms"] == book["quote_ms"],
                    "LOCAL_OI_BOOK_MISMATCH")
            times[side], observations[side] = row["seen_ms"], row
        else:
            require(_positive(book["oi"]) and cut - 240000 <= stamp(book["oi_ms"]) <= book["received_ms"],
                    "UNVERIFIED_OI")
            times[side] = book["oi_ms"]
        legs[side] = term, book
    if local:
        same_stream(observations["CE"], observations["PE"])
    require(abs(times["CE"] - times["PE"]) <= max_age, "OI_CLOCK_SKEW")
    # This lane requires same-day expiry. A generic derivatives session may
    # run longer than the expiring contract and overstate the time left.
    expiry_ms = s.at(session_spec(s.day, OPTIONS, index_expiry=s.day).close_min)
    require(frame["expiry_ms"] == expiry_ms, "EXPIRY_CLOCK_MISMATCH")
    years = (expiry_ms - cut) / (YEAR_SECONDS * 1000)
    evidence = rank(strike, atm, legs, years)
    state = dict(state, greeks=evidence)
    side = evidence["side"]
    other = "PE" if side == "CE" else "CE"
    term, book = legs[side]
    if book["oi"] <= legs[other][1]["oi"]:
        return dict(state, reason="NO_OI_DOMINANCE")
    prior = old["history"][side]
    if not prior:
        return dict(state, reason="LOW_ANCHOR_WARMUP")
    previous = prior["bars"][-1]["close"]
    history = state["history"][side]
    bar, volume = history["bars"][-1], history["prior_volume"]
    peak = next((p for p in reversed(prior["pivots"]) if p["kind"] == "high"), None)
    broken = peak and previous <= peak["price"] < bar["close"]
    surge = (volume and 10 * previous < 13 * prior["low"] <= 10 * bar["close"]
             and 40 * bar["volume"] >= 5 * volume)
    if not (broken or surge):
        return dict(state, reason="NO_FRESH_THETA_BREAK")
    return dict(state, reason="PIVOT_BREAK" if broken else "VOLUME_SURGE",
                candidate=_candidate(term, book, 50))


def _position(frame, old, state):
    """Optional S3 EMA exit. Fill, peak, price stops and scale-outs belong to the caller."""
    pos = frame["position"]
    require(pos["contract_key"] in {t["contract_key"] for t in state["pair"].values()}
            and _positive(pos["entry_paise"]) and 0 < stamp(pos["filled_ms"]) <= frame["received_ms"],
            "POSITION_MISMATCH")
    if state["name"] == "S3":
        for side, term in state["pair"].items():
            if term["contract_key"] != pos["contract_key"]:
                continue
            climax = old["history"][side].get("climax_ms")
            history = state["history"][side]
            if (climax and stamp(pos["filled_ms"]) and pos["filled_ms"] < climax
                    and _positive(pos["entry_paise"], pos.get("peak_paise"))
                    and 2 * pos["peak_paise"] > 5 * pos["entry_paise"]
                    and history["bars"][-1]["close"] < history["ema5"]):
                return dict(state, reason="CLIMAX_REVERSAL", exit_reason="CLIMAX_REVERSAL")
    return dict(state, reason="POSITION_OPEN")


def evaluate(name, session, minute, expiry, frame, previous, *, local=False):
    """Reduce one expiry observation. Never mutate the caller's history or carry a trigger."""
    s = session
    state = {}
    try:
        managing = isinstance(frame, dict) and frame.get("position") is not None
        max_age = 1000
        if local and name == "S4" and not managing and isinstance(frame, dict):
            require(frame.get("timing_policy") in (None, GRACE), "UNKNOWN_LOCAL_TIMING")
            if frame.get("timing_policy") == GRACE:
                max_age += BOOK_MARGIN_MS
        require(name in STOP and type(minute) is int
                and START <= minute < (918 if managing else STOP[name]), "WINDOW_BLOCKED")
        require(s.regular and expiry == s.day, "NOT_EXPIRY_DAY")
        require(frame and frame["symbol"] == s.symbol and frame["session"] == s.day
                and frame["expiry"] == expiry and frame["end_ms"] == s.at(minute), "FRAME_SCOPE")
        cut = stamp(frame["received_ms"])
        end = s.at(minute)
        require(end <= cut <= end + GRACE_MS, "LATE_EXPIRY_FRAME")
        variant = frame["variant"]
        require(variant == "close" or (name == "S3" and variant == "bid"), "INVALID_VARIANT")
        if not managing or minute == START:
            require(_positive(frame["spot_paise"]) and cut - 5000 <= stamp(frame["spot_ms"]) <= cut,
                    "STALE_SPOT")
            require(_positive(frame["vix_bps"]) and cut - 5000 <= stamp(frame["vix_ms"]) <= cut,
                    "STALE_VIX")
        if minute == START:
            require(not previous or "pair" not in previous, "DUPLICATE_OPENING")
            opening = _opening(s, name, frame["opening"], cut)
            require(frame["vix_bps"] <= 1550, "VIX_VETO")
        else:
            require(previous.get("name") == name and previous.get("scope") == s.key
                    and previous.get("minute") == minute - 1 and previous.get("variant") == variant,
                    "EXPIRY_SEQUENCE_GAP")
            opening = previous["opening"]
        label = frame.get("recovery")
        recorded = (frame["opening"] if minute == START else opening).get("recovery")
        if label or recorded:
            require(local and name == "S4" and label == recorded and label["source"] == HISTORY_SOURCE
                    and s.at(OPEN) < stamp(label["received_ms"]) < s.at(FILTER)
                    and 0 < label["minutes"] < FILTER - OPEN, "INVALID_RECOVERY_SCOPE")
            opening = dict(opening, recovery=label)
        terms, ladder = _master(s, frame, end)
        refresh = (name == "S3" and minute <= START + 40 and minute % 10 == 0
                   and not managing)
        if minute != START:
            for term in previous["pair"].values():
                require(terms.get(term["contract_key"]) == term, "PINNED_TERM_CHANGED")
        pair = (_scan(name, s, frame, terms, cut, max_age) if minute == START or refresh else previous["pair"])
        base = dict(name=name, scope=s.key, minute=minute, variant=variant, opening=opening, pair=pair)
        if minute == START or pair != previous["pair"]:
            return dict(base, reason="PAIR_PINNED", history={side: {} for side in SIDES})
        history = {}
        for side, term in pair.items():
            row = frame["bars"].get(term["contract_key"])
            history[side] = _observe(term, row, end, cut, previous["history"][side])
        state = dict(base, history=history)
        if managing:
            return _position(frame, previous, state)
        require(frame["vix_bps"] <= 1550, "VIX_VETO")
        for term in pair.values():
            _book(term, frame["books"].get(term["contract_key"]), cut, max_age)
        if name == "S3":
            return _s3(s, frame, previous, state)
        return _s4(s, frame, ladder, previous, state, local=local, max_age=max_age)
    except MissingEvidence as exc:
        return dict(state, reason=str(exc))
    except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
        return dict(state, reason="INVALID_EXPIRY_EVIDENCE")
