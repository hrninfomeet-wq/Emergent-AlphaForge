"""Read-only Flow history. Never create, advance or repair a live plan on a history read."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
import time

from app.chart_data import IST
from app.chart_premium_flow import (FlowSource, current_tape, flow_frame, live_receipts,
                                    saved_index, saved_option, terms_match)
from app.chart_premium_signals import SYMBOLS, TERMS
from app.instruments import AUX_INSTRUMENT_KEYS, INSTRUMENT_KEYS
from app.premium_candle_study import candle_study, study_days
from app.premium_chart import _prefix
from app.premium_flow import VERSION
from app.premium_forward import MINUTE


def paper_row(trade):
    """Keep the original quote limit, fill and unresolved exit distinct."""
    plan = trade["plan"]
    state = trade["state"]
    filled = trade.get("buy") is not None and trade.get("bought_ms") is not None
    closed = state == "closed"
    return dict(id=plan["id"], contract=trade["contract"], decision_ms=trade["decision_ms"],
                status="unresolved" if state == "unknown" and filled else state, filled=filled,
                limit=trade["limit"], entry=trade["buy"] if filled else trade["limit"],
                entry_ms=trade["bought_ms"] if filled else trade["decision_ms"] - MINUTE,
                stop=trade["stop"], target1=plan["target1"], target2=trade["target2"],
                target1_hit=False, reason=plan.get("reason") or "Ranked option",
                exit_reason=trade.get("reason"), exit=trade.get("sell") if closed else None,
                exit_ms=trade.get("ended_ms") if closed else None, net=trade.get("net") if closed else None)


class ReviewSource(FlowSource):
    """Allow complete after-close copies only inside the dated history viewer.

    Never splice tapes or let an end-of-day copy enter a live decision cache.
    """
    def __init__(self, archive):
        super().__init__()
        self.tapes = {t["instrument"]["instrument_key"]: t for t in (archive or {}).get("tapes", [])}
        self.supplemented = False

    def supplement(self, key, start, count, bars, contract=None):
        tape = self.tapes.get(key)
        if not tape or _prefix(bars, start, option=bool(contract)) >= count:
            return bars
        if contract and any(tape["instrument"].get(k) != contract.get(k) for k in TERMS):
            return bars
        replacement = tape["bars"][:count]
        if _prefix(replacement, start, option=bool(contract)) != count:
            return bars
        self.supplemented = True
        return replacement

    async def read(self, db, service, symbol, day, start, count, live, clock):
        if live:
            raise ValueError("Closing candles are for history only.")
        spot, book, vix, previous = await super().read(db, service, symbol, day, start, count, False, clock)
        return (self.supplement(INSTRUMENT_KEYS[symbol], start, count, spot), book,
                self.supplement(AUX_INSTRUMENT_KEYS["INDIAVIX"], start, count, vix), previous)

    async def replay_option(self, db, symbol, quote, start, count):
        contract, bars = await saved_option(db, symbol, quote, start, count)
        if not contract or not terms_match(contract, quote):
            return None, []
        return contract, self.supplement(contract["instrument_key"], start, count, bars, contract)


async def series_for(db, service, symbol, day, start, count, contract, today, clock, review):
    """Prefer the dated warehouse. A missing chart must never remove the signal."""
    try:
        if contract:
            actual, bars = await review.replay_option(db, symbol, contract, start, count)
            if not actual or actual.get("lot_size") != contract.get("lot_size"):
                bars = []
        else:
            bars = await saved_index(db, symbol, start, count)
            bars = review.supplement(INSTRUMENT_KEYS[symbol], start, count, bars)
        if not bars and day == today and count:
            key = contract["instrument_key"] if contract else next(k for k, v in SYMBOLS.items() if v == symbol)
            _, bars = await current_tape(service, key, start, count, clock, contract)
        return [b for b in bars if start <= b["time"] < start + count*60]
    except Exception:
        # A transient market-data error must not hide stored records or cause
        # a fallback to a different contract when an expired token is recycled.
        return []


async def history(db, service, instrument, day=None, source="auto", strict_chop=False, *, clock=time.time):
    wall = int(clock()*1000)
    today = datetime.fromtimestamp(wall/1000, IST).date().isoformat()
    exact = instrument.get("kind") == "option"
    key = instrument.get("underlying_key" if exact else "instrument_key")
    symbol = SYMBOLS.get(key)
    if not symbol or instrument.get("kind") not in ("index", "option"):
        raise ValueError("Choose NIFTY or SENSEX, or one of their dated options.")
    if source not in ("auto", "recorded", "paper", "replay", "candles"):
        raise ValueError("Unknown history source.")
    end = min(today, instrument["expiry"]) if exact else today
    if day and (date.fromisoformat(day).isoformat() != day or day > end):
        raise ValueError("Choose a session no later than today or the option expiry.")
    arm = "flow_chop" if strict_chop else "flow"
    trade_query = dict(symbol=symbol, arm=arm)
    if exact:
        trade_query.update({"contract."+k: instrument[k] for k in ("instrument_key", "expiry", "strike", "option_type")})
    dates, paper_days, saved_times, candle_days = await asyncio.gather(
        db.chain_snapshots.distinct("session_date", {"instrument": symbol, "received_at_ms": {"$gt": 0, "$lte": wall}}),
        db.premium_forward_trades.distinct("day", trade_query),
        db.premium_flow_receipts.distinct("plan.decision_ms", {"plan.contract.underlying_key": key}),
        study_days(db, symbol, end, wall))
    saved_days = [datetime.fromtimestamp(ms/1000, IST).date().isoformat()
                  for ms in saved_times if isinstance(ms, int) and 0 < ms <= wall]
    flow_days = {d for d in dates + paper_days + saved_days if isinstance(d, str) and d <= end}
    sessions = sorted(flow_days | candle_days, reverse=True)
    chosen = day or max(flow_days or candle_days, default=end)
    if chosen not in sessions:
        sessions = sorted([*sessions, chosen], reverse=True)
    start = int(datetime.fromisoformat(chosen+"T09:15:00+05:30").timestamp())
    count = max(0, min(375, (wall//1000-start)//60))
    cutoff = min(wall, (start+375*60)*1000)
    review = ReviewSource(await db.premium_review_tapes.find_one({"_id": chosen}) if count == 375 else None)
    recorded, trades = await asyncio.gather(
        live_receipts(db, chosen, instrument, strict_chop),
        db.premium_forward_trades.find(dict(trade_query, day=chosen)).to_list(length=2))
    records = [r["row"] for r in recorded.values()]
    quotes = [paper_row(t) for t in trades]
    study_note = None
    if source == "auto":
        source = ("recorded" if records else "paper" if quotes else
                  "candles" if chosen in candle_days and chosen not in dates else "replay")
    if source == "candles":
        rows, reason, study_note = await candle_study(db, symbol, chosen, start, count,
                                                      instrument if exact else None, strict_chop, review)
    elif source == "replay":
        response = await flow_frame(service, instrument, "1m", cutoff, db=db, source=review,
                                    clock=clock, strict_chop=strict_chop)
        rows = response["signals"]
        reason = response.get("reason")
    else:
        rows = records if source == "recorded" else quotes
        reason = ("No saved chart signal for this selection. Try bar replay or the underlying index."
                  if source == "recorded" else "No matching ranked paper attempt was recorded for this selection.")
    rows = sorted(rows, key=lambda r: r["decision_ms"])
    if any(r["contract"]["underlying_key"] != key or
           (exact and not terms_match(instrument, r["contract"])) or
           not start*1000 <= r["decision_ms"] <= cutoff or
           any(r.get(k) and r[k] > cutoff for k in ("entry_ms", "exit_ms")) for r in rows):
        raise ValueError("The stored signal does not match this session or contract.")
    charts = {}
    if rows:
        spot, *options = await asyncio.gather(*(
            series_for(db, service, symbol, chosen, start, count, c, today, clock, review)
            for c in [None, *(r["contract"] for r in rows)]))
        charts = dict(index=spot, options={r["id"]: bars for r, bars in zip(rows, options)})
    return dict(version=VERSION, instrument=instrument, symbol=symbol, index_key=key,
                day=chosen, sessions=sessions, source=source, strict_chop=strict_chop,
                candle_only=sorted(candle_days-flow_days, reverse=True), study_note=study_note,
                as_of_ms=cutoff, recorded_count=len(records), paper_count=len(quotes),
                signals=rows, charts=charts, closing_candles=review.supplemented, reason=reason if not rows else None)
