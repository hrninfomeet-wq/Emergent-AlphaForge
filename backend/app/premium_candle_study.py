"""Closed-session pullback comparisons only. No chain, burst or live plan writes."""
import asyncio
from datetime import date, datetime

from app.chart_data import IST
from app.chart_premium_flow import saved_index
from app.instruments import INSTRUMENT_KEYS, UNDERLYING_META, contract_identity_key
from app.premium_chart import SPREAD, _prefix, tick
from app.premium_flow import evaluate_flow
from app.session_spec import SESSION_OPEN_MIN, session_spec

# Use the same window as the fixed-strike research panel, through the 15:00 open.
COUNT = 346


async def study_days(db, symbol, end, wall):
    """Index seeks at 09:29 avoid scanning every contract or every bar."""
    last = int(datetime.fromisoformat(end + "T09:29:00+05:30").timestamp()) * 1000
    stamps = [last-i*86_400_000 for i in range(90) if last-i*86_400_000+60_000 <= wall]
    times, copies = await asyncio.gather(
        db.candles_1m.distinct("ts", {"instrument": symbol, "ts": {"$in": stamps}}),
        db.premium_review_tapes.distinct("_id", {"_id": {"$lte": end},
            "tapes.instrument.instrument_key": INSTRUMENT_KEYS[symbol]}))
    return {datetime.fromtimestamp(t/1000, IST).date().isoformat() for t in times
            if isinstance(t, int)} | {d for d in copies if d <= end}


async def atm_contracts(db, symbol, day, spot):
    # Pin to the completed 09:29 candle before inspecting any option returns.
    step = UNDERLYING_META[symbol]["strike_step"]
    strike = int(spot[14]["close"]/step + .5) * step
    doc = await db.option_contracts.find_one(
        {"underlying": symbol, "expiry_date": {"$gte": day}}, {"expiry_date": 1}, sort=[("expiry_date", 1)])
    if not doc or (date.fromisoformat(doc["expiry_date"]) - date.fromisoformat(day)).days > 7:
        return [], "Nearest dated expiry unavailable."
    expiry = doc["expiry_date"]
    contracts = []
    for side in ("CE", "PE"):
        rows = await db.option_contracts.find(dict(underlying=symbol, expiry_date=expiry, strike=strike,
            side=side), {"instrument_key": 1, "lot_size": 1}).to_list(length=5)
        identities = {(contract_identity_key(r["instrument_key"], expiry), r.get("lot_size")) for r in rows}
        if len(identities) != 1:
            continue
        key, lot = identities.pop()
        if not key.endswith("|" + expiry) or type(lot) is not int or lot <= 0:
            continue
        contracts.append(dict(kind="option", instrument_key=key.rsplit("|", 1)[0], underlying_key=INSTRUMENT_KEYS[symbol],
                              strike=strike, expiry=expiry, option_type=side, lot_size=lot))
    return contracts, f"09:30 ATM · {strike} · {expiry} expiry"


async def candle_study(db, symbol, day, start, count, exact, strict, review):
    spec = session_spec(day)
    if spec.open_min != SESSION_OPEN_MIN or spec.expected_candles < COUNT or count < COUNT:
        return [], "Available after 15:01 IST on regular sessions.", None
    spot = review.supplement(INSTRUMENT_KEYS[symbol], start, COUNT, await saved_index(db, symbol, start, COUNT))
    if _prefix(spot, start, option=False) < 15:
        return [], "Missing opening candles. Cannot confirm the 09:30 reference.", None
    if exact:
        contracts, note = [exact], f"Exact contract · {exact['strike']:g} {exact['option_type']} · {exact['expiry']} expiry"
    else:
        contracts, note = await atm_contracts(db, symbol, day, spot)
        if not contracts:
            return [], "Dated contract terms unavailable.", note
    rows, incomplete, blocked = [], len(contracts) < (1 if exact else 2), False
    for c in contracts:
        contract, bars = await review.replay_option(db, symbol, c, start, COUNT)
        if not contract or contract["lot_size"] != c["lot_size"]:
            incomplete = True
            continue
        identity = contract_identity_key(c["instrument_key"], c["expiry"])
        state, row = evaluate_flow(bars, spot, start, COUNT, symbol, c["option_type"], c["lot_size"],
            identity, expiry=c["expiry"], strike=c["strike"], square=COUNT-1, profile="guarded",
            strict_chop=strict, flows=None)
        incomplete |= state in ("gap", "unresolved") or _prefix(bars, start, option=True) < COUNT
        blocked |= state == "filtered"
        if row:
            i = (row["decision_ms"] // 1000 - start)//60 - 1
            row.update(contract=contract, limit=tick(bars[i]["close"] * (1 + SPREAD), True))
            if state == "gap":
                row.update(status="unknown", filled=False)
            rows.append(row)
    if incomplete or _prefix(spot, start, option=False) < COUNT:
        note += " · Incomplete data"
        reason = "Missing contract data or traded minutes. No complete setup to show."
    elif blocked:
        reason = "Strict sideways filter blocked the setup."
    else:
        reason = "No qualifying guarded pullback in these candles."
    return rows, reason, note
