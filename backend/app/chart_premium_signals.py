"""Read-only adapter between the chart catalogue, closed candles and the pullback study."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime

from app.chart_data import IST, chart_session
from app.chart_research import closed_bars
from app.instruments import INSTRUMENT_KEYS, contract_identity_key
from app.premium_chart import FIRST_DECISION, VERSION, evaluate
from app.session_spec import SESSION_OPEN_MIN

SYMBOLS = {INSTRUMENT_KEYS[k]: k for k in ("NIFTY", "SENSEX")}
TERMS = ("instrument_key", "kind", "expiry", "strike", "option_type", "underlying_key", "lot_size")
MESSAGES = {
    "waiting": "Watching for an afternoon pullback every 5 minutes through 14:30 IST.",
    "no_setup": "No qualifying pullback by 14:30 IST.",
    "gap": "Need consecutive closed index and traded option minutes from 09:15 IST.",
    "pending": "Limit for the next open after a one-minute wait. No order is sent.",
    "missed": "Limit expired or setup invalidated. No simulated fill today.",
    "open": "T1 is a milestone. Exit at SL, T2 or the time limit.",
    "unresolved": "Missing traded option minute after entry. Outcome unknown.",
}


async def premium_frame(service, instrument, timeframe, as_of_ms=None, *, clock=time.time):
    wall = int(clock() * 1000)
    cutoff = as_of_ms if as_of_ms is not None else wall
    if not 0 < cutoff <= wall:
        raise ValueError("Invalid premium replay time")
    local = datetime.fromtimestamp(cutoff / 1000, IST)
    day = local.date().isoformat()
    symbol = SYMBOLS.get(instrument.get("underlying_key"))
    lot = instrument.get("lot_size")
    if (timeframe not in ("1m", "5m") or instrument.get("kind") != "option" or not symbol
            or instrument.get("option_type") not in ("CE", "PE")
            or instrument.get("expiry", "") < day or type(lot) is not int or lot <= 0
            or not instrument.get("instrument_key", "").startswith(
                "NSE_FO|" if symbol == "NIFTY" else "BSE_FO|")):
        raise ValueError("Choose a dated NIFTY or SENSEX call or put with a known lot size")

    def frame(status, reason, signal=None):
        return dict(instrument=instrument, timeframe=timeframe, as_of_ms=cutoff, version=VERSION,
                    status=status, reason=reason, signals=[signal] if signal else [])

    spec = chart_session(day, instrument)
    if not spec.expected_candles or spec.open_min != SESSION_OPEN_MIN or spec.close_min <= 900:
        return frame("waiting", "Outside a regular session. Use Bar replay for prior sessions.")
    start = int(local.replace(hour=9, minute=15, second=0, microsecond=0).timestamp())
    count = (cutoff // 1000 - start) // 60
    if count <= FIRST_DECISION:
        return frame("waiting", "First check at 12:05 IST. Use Bar replay for prior sessions.")

    # A fixed historical boundary shares the chart cache across adjacent replay
    # steps. Cut the returned candles again at the exact cursor before analysis.
    before = start + (spec.close_min - spec.open_min) * 60 if as_of_ms is not None else None
    underlying = instrument["underlying_key"]
    option, index = await asyncio.gather(
        service.history(instrument["instrument_key"], "1m", limit=600, before=before),
        service.history(underlying, "1m", limit=600, before=before))
    if (any(option["instrument"].get(k) != instrument.get(k) for k in TERMS)
            or index["instrument"].get("instrument_key") != underlying
            or index["instrument"].get("kind") != "index"
            or any(h.get("timeframe") != "1m" for h in (option, index))):
        raise ValueError("Candle identity changed. Reselect the contract.")

    def prefix(history):
        return [b for b in closed_bars(history, "1m", clock())
                if start <= b["time"] and (b["time"] + 60) * 1000 <= cutoff]

    identity = contract_identity_key(instrument["instrument_key"], instrument["expiry"])
    state, trade = evaluate(prefix(option), prefix(index), start, count, symbol,
                            instrument["option_type"], lot, identity)
    if state == "closed":
        sign = "−" if trade["net"] < 0 else "+"
        text = f"{trade['exit_reason']} · One lot after costs {sign}₹{abs(trade['net']):,.2f}"
    else:
        text = MESSAGES[state]
    if trade:
        text += f" · Index strength {trade['score']:.2f} vs {trade['threshold']:.2f} required"
    status = "ready" if trade else "unavailable" if state == "gap" else "waiting"
    return frame(status, text, trade)
