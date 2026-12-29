"""S7, SENSEX only. Pure observation rules. Prices in rupees at the API boundary."""
from math import isfinite
from statistics import median

from app.chain_snapshot import CHAIN_SOURCE
from ..config import MINUTE, OPEN, SIDES
from ..terms import paise, require, stamp

VERSION = "s7-adaptive-v1"
FIRST, CLOSE = OPEN + 16, 15 * 60 + 30
HISTORY = 12  # ten completed baseline minutes, test and confirmation
BOOK_AGE = 5_000
CHAIN_AGE = 75_000
TICK = 5  # SENSEX option tick, paise


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def _valid(row):
    o, h, low, c = (paise(row.get(k)) for k in ("open", "high", "low", "close"))
    return 0 < low <= min(o, c) <= max(o, c) <= h


def spot_turn(rows):
    require(len(rows) == 16 and all(map(_valid, rows)), "INVALID_SPOT")
    x, y = rows[-2:]
    if (x["low"] == min(r["low"] for r in rows[:-1]) and y["low"] >= x["low"]
            and y["close"] > max(y["open"], x["high"])):
        return "CE"
    if (x["high"] == max(r["high"] for r in rows[:-1]) and y["high"] <= x["high"]
            and y["close"] < min(y["open"], x["low"])):
        return "PE"
    return None


def recovery(rows):
    """Drawdown is descriptive. Only pre-test traded bars define normal range and volume."""
    require(len(rows) == HISTORY and all(_valid(r) and _number(r.get("volume")) and r["volume"] >= 0
                                         for r in rows), "INVALID_PREMIUM_HISTORY")
    traded = [r for r in rows[:-2] if r["volume"] > 0]
    require(len(traded) >= 6 and rows[-3]["volume"] > 0, "SPARSE_PREMIUM_HISTORY")
    x, y = rows[-2:]
    if (x["volume"] <= 0 or x["low"] >= rows[-3]["close"] or y["low"] < x["low"]
            or y["close"] <= max(x["high"], y["open"])):
        return None
    typical = median(paise(r["high"]) - paise(r["low"]) for r in traded)
    volume = median(r["volume"] for r in traded)
    rise = paise(y["close"]) - paise(x["low"])
    if typical <= 0 or rise < typical or y["volume"] < volume:
        return None
    peak = max(r["high"] for r in traded)
    return dict(drawdown_pct=round(100 * (1 - x["low"] / peak), 4), reference_high=peak,
                test_low=x["low"], test_high=x["high"], rebound=rise / 100,
                normal_range=typical / 100, volume_ratio=round(y["volume"] / volume, 4))


def book_ok(ask, bid, offers, bids, lot):
    a, b = paise(ask), paise(bid)
    return (0 < b < a and a % TICK == b % TICK == 0 and 100 * (a - b) <= a
            and _number(offers) and _number(bids) and min(offers, bids) >= lot > 0)


def _tables(s, expiry, documents, now):
    require(len(documents) == 6, "CHAIN_GAP")
    first = documents[0]
    latest = stamp(first.get("received_at_ms"))
    require(0 <= now - latest <= CHAIN_AGE, "STALE_CHAIN")
    tables = []
    for j, doc in enumerate(documents):
        ts, start, end = (stamp(doc.get(k)) for k in ("ts", "captured_at_ms", "received_at_ms"))
        require(doc.get("instrument") == s.symbol == "SENSEX" and doc.get("underlying_key") == s.index_key
                and doc.get("session_date") == s.day and doc.get("source") == CHAIN_SOURCE
                and doc.get("requested_expiry_date") == doc.get("expiry_date") == expiry >= s.day,
                "WRONG_CHAIN")
        require(ts == first["ts"] - j * MINUTE and ts % MINUTE == 0 and s.at(OPEN) <= ts <= start < ts + MINUTE
                and start <= end <= min(now, start + BOOK_AGE), "CHAIN_CLOCK")
        table = {r["strike"]: r for r in doc["strikes"]}
        require(table and len(table) == doc["strike_count"] == len(doc["strikes"]), "CHAIN_ROWS")
        tables.append(table)
    require(abs(latest - end - 5 * MINUTE) <= 10_000, "OI_WINDOW")
    return tables


def screen(s, expiry, docs, master, now, side):
    """Match dated leg IDs before comparing OI. Never rank or cut by moneyness or drawdown."""
    tables = _tables(s, expiry, docs, now)
    picks, matched = [], 0
    for strike, row in tables[0].items():
        pair = {}
        for kind in SIDES:
            field = kind.lower()
            leg = row.get(field) or {}
            term = master.get(leg.get("instrument_key"))
            if not term or term["strike"] != strike or term["side"] != kind or term["expiry"] != expiry:
                continue
            matched += 1
            series = [t.get(strike, {}).get(field) or {} for t in tables]
            if all(z.get("instrument_key") == term["instrument_key"] and _number(z.get("oi"))
                   and z["oi"] > 0 for z in series):
                pair[kind] = term, series, leg["oi"] - series[-1]["oi"]
        if len(pair) != 2:
            continue
        ce, pe = pair["CE"][2], pair["PE"][2]
        if not (ce < 0 < pe if side == "CE" else pe < 0 < ce):
            continue
        term, series, _ = pair[side]
        volumes = [z.get("volume") for z in series]
        if (not all(_number(v) and v >= 0 for v in volumes) or volumes[0] <= volumes[-1]
                or any(a < b for a, b in zip(volumes, volumes[1:]))):
            continue
        quote = tuple(series[0].get(k) for k in ("ask_price", "bid_price", "ask_qty", "bid_qty"))
        if book_ok(*quote, term["lot_size"]):
            picks.append(dict(term=term, quote=quote, ce=ce, pe=pe, capture=docs[0]["captured_at_ms"],
                              seen=docs[0]["received_at_ms"], volume=volumes[0] - volumes[-1]))
    picks.sort(key=lambda p: (1 - p["quote"][1] / p["quote"][0], -p["volume"], p["term"]["strike"]))
    return picks, matched


def _fresh(row, key, boundary, now):
    if not row or row.get("instrument_key") != key or row.get("source") != "upstox_ws_v3":
        return False
    frame, seen = stamp(row.get("received_ts")), stamp(row.get("ingest_ts"))
    return (row.get("initial_snapshot") is False and not row.get("inferred_clock")
            and row.get("stream_connection") and 0 < stamp(row.get("stream_connected_ms")) <= frame
            and max(now - BOOK_AGE, boundary) <= frame <= seen <= now)


def levels(ask):
    # Round upward to the market grid, including the protective bid threshold.
    return tuple(((paise(ask) * pct + 100 * TICK - 1) // (100 * TICK)) * TICK / 100
                 for pct in (88, 120, 130))


def marker(s, minute, pick, test, move, index, option, now):
    """Actual observation clock (never candle open). No master vote or executable plan."""
    term = pick["term"]
    key, side = term["instrument_key"], term["side"]
    b = s.at(minute)
    require(s.symbol == "SENSEX" and FIRST <= minute < CLOSE and b <= now < b + MINUTE
            and 0 <= now - pick["seen"] <= CHAIN_AGE, "DECISION_CLOCK")
    require(_fresh(index, s.index_key, b, now) and max(b, now - BOOK_AGE) <= stamp(index.get("ts")) <= now
            and paise(index.get("last_price")), "STALE_SPOT")
    spot = index["last_price"]
    if not (spot > test["high"] if side == "CE" else spot < test["low"]):
        return None
    if _fresh(option, key, b, now):
        require(option.get("expiry_date", term["expiry"]) == term["expiry"]
                and all(option.get(k, term[k]) == term[k] for k in ("contract_key", "side", "strike", "expiry")),
                "WRONG_BOOK_CONTRACT")
        quote = tuple(option.get("best_" + field) for field in
                      ("ask_price", "bid_price", "ask_quantity", "bid_quantity"))
        source, clock = "WS_FRAME", option["received_ts"]
    else:
        require(max(b, now - BOOK_AGE) <= pick["capture"] <= pick["seen"] <= now, "STALE_BOOK")
        quote, source, clock = pick["quote"], "CHAIN_LOCAL", pick["capture"]
    require(book_ok(*quote, term["lot_size"]), "ILLIQUID_BOOK")
    ask, bid = quote[:2]
    if bid <= move["test_high"] or bid - move["test_low"] + 1e-9 < move["normal_range"]:
        return None
    stop, target, target2 = levels(ask)
    details = dict(**move, premium_basis="Best ask", bid=bid, book_source=source, quote_ms=clock,
                   ce_oi_change=pick["ce"], pe_oi_change=pick["pe"], oi_ms=pick["seen"],
                   spot_invalidation=test["low" if side == "CE" else "high"])
    return dict(id=f"{VERSION}:{s.symbol}:{s.day}:{minute}:{term['contract_key']}", signal_id=None,
                kind="shadow", mode="shadow", strategy="S7", observation_only=True,
                variant="adaptive_reversal", reason="ADAPTIVE_REVERSAL", symbol=s.symbol,
                session=s.day, expiry=term["expiry"], side=side, strike=term["strike"],
                contract_key=term["contract_key"], instrument_key=key, decision_ms=now, observed_ms=now,
                spot=spot, premium=ask, stop=stop, target=target, target2=target2, details=details)
