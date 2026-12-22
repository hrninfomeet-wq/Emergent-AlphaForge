"""Data Warehouse v2 — cache-first MongoDB candles with integrity hashes, coverage map, dedup, sync state."""
from __future__ import annotations
import asyncio
import hashlib
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from app.db import get_db
from app.yfinance_source import fetch_1m
from app.nse_calendar import MUHURAT_SESSIONS, trading_days_in_range, expected_candle_count, is_trading_day
from app.session_spec import SPOT, SESSION_OPEN_MIN, expected_candle_count as expected_candles_for, session_rows_mask

log = logging.getLogger(__name__)

#: IST. Option-flow session boundaries are computed against this.
IST_TZ = timezone(timedelta(hours=5, minutes=30))

# Pre-2026-08-03 full cash session. Kept as a fallback only — the audit resolves
# each date through the calendar instead, so a Muhurat evening session expects its
# real 60 bars and a non-trading day expects none.
EXPECTED_1M_CANDLES_PER_DAY = 375


def _hash_day(rows: pd.DataFrame) -> str:
    if rows.empty:
        return ""
    ordered = rows.sort_values("ts")
    payload = ordered[["ts", "open", "high", "low", "close", "volume"]].to_json(orient="values").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def _ms_to_ist_date(ms: int) -> date:
    return pd.Timestamp(int(ms), unit="ms", tz="UTC").tz_convert("Asia/Kolkata").date()


def _ist_day_bounds_ms(date_str: str) -> tuple[int, int]:
    start = pd.Timestamp(date_str, tz="Asia/Kolkata")
    end = start + pd.Timedelta(days=1) - pd.Timedelta(milliseconds=1)
    return int(start.tz_convert("UTC").value // 10**6), int(end.tz_convert("UTC").value // 10**6)


def summarize_audit_days(
    instrument: str,
    expected_dates: List[str],
    stored_counts: Dict[str, int],
    stored_hashes: Dict[str, str],
    computed_hashes: Dict[str, str],
    expected_per_day: Optional[int] = None,
    segment: str = SPOT,
) -> Dict[str, Any]:
    """Classify each date's stored candles against what that date should hold.

    `expected_per_day` pins every date to one count. Leaving it None — the default —
    resolves each date through the calendar, the same way `get_coverage` already
    does. That is what makes the audit correct for *any* window the caller asks
    for: a Muhurat evening session expects its real 60 bars rather than reading
    "incomplete" at 60/375, a market holiday expects none, and (with `segment`)
    a post-2026-08-03 option day expects 385.

    A date can legitimately expect zero — a holiday, or a stray weekend row that
    reached storage from a live/retry path. Those are reported honestly rather
    than folded into "missing": `not_a_session` when nothing is stored (correct,
    not a defect) and `unexpected_session` when data exists on a day the exchange
    was closed (a real anomaly worth surfacing).
    """
    days: List[Dict[str, Any]] = []
    for date_str in expected_dates:
        expected = (
            expected_per_day if expected_per_day is not None
            else expected_candles_for(date_str, segment)
        )
        stored_count = int(stored_counts.get(date_str, 0) or 0)
        stored_hash = stored_hashes.get(date_str)
        computed_hash = computed_hashes.get(date_str)
        hash_ok = bool(stored_hash and computed_hash and stored_hash == computed_hash)

        if expected > 0:
            coverage_pct = min(100.0, round((stored_count / expected) * 100, 2))
        else:
            # Nothing was due. Full coverage if nothing is stored; 0 if data
            # exists that should not, so it cannot inflate an average.
            coverage_pct = 100.0 if stored_count <= 0 else 0.0

        if expected <= 0:
            status = "unexpected_session" if stored_count > 0 else "not_a_session"
        elif stored_count <= 0:
            status = "missing"
        elif stored_count < expected:
            status = "incomplete"
        elif stored_count > expected:
            # More bars than the session can hold — stale-feed artifacts stamped
            # outside market hours. Flat-375 arithmetic filed these as "ok"
            # because the count merely cleared the bar; they are not ok.
            status = "surplus"
        elif stored_hash and computed_hash and stored_hash != computed_hash:
            status = "hash_mismatch"
        elif not stored_hash or not computed_hash:
            status = "unverified"
        else:
            status = "ok"

        days.append({
            "date": date_str,
            "expected_candles": expected,
            "stored_candles": stored_count,
            "coverage_pct": coverage_pct,
            "stored_hash": stored_hash,
            "computed_hash": computed_hash,
            "hash_ok": hash_ok,
            "status": status,
        })

    # Only days that expected candles are sessions; a holiday in the window is not
    # a shortfall, so it must not count against completeness either way.
    session_days = sum(1 for d in days if d["expected_candles"] > 0)
    distinct_expected = {d["expected_candles"] for d in days if d["expected_candles"] > 0}

    summary = {
        "instrument": instrument.upper(),
        "expected_days": len(expected_dates),
        "session_days": session_days,
        "complete_days": sum(1 for d in days if d["status"] == "ok"),
        "missing_days": sum(1 for d in days if d["status"] == "missing"),
        "incomplete_days": sum(1 for d in days if d["status"] == "incomplete"),
        "surplus_days": sum(1 for d in days if d["status"] == "surplus"),
        "hash_mismatch_days": sum(1 for d in days if d["status"] == "hash_mismatch"),
        "unverified_days": sum(1 for d in days if d["status"] == "unverified"),
        "unexpected_session_days": sum(1 for d in days if d["status"] == "unexpected_session"),
        "not_a_session_days": sum(1 for d in days if d["status"] == "not_a_session"),
        "stored_candles": sum(int(d["stored_candles"]) for d in days),
        # True sum of per-day expectations, not len(dates) x a flat number.
        "expected_candles": sum(int(d["expected_candles"]) for d in days),
        # Only meaningful when every session in the window expects the same count;
        # None means the window mixes session lengths — read days[].expected_candles.
        "expected_per_day": next(iter(distinct_expected)) if len(distinct_expected) == 1 else None,
        "calendar_assumption": "nse_trading_calendar",
    }
    summary["complete"] = (
        session_days > 0
        and summary["complete_days"] == session_days
        and summary["missing_days"] == 0
        and summary["incomplete_days"] == 0
        and summary["surplus_days"] == 0
        and summary["hash_mismatch_days"] == 0
        and summary["unverified_days"] == 0
        and summary["unexpected_session_days"] == 0
    )
    if expected_dates:
        summary["start_date"] = expected_dates[0]
        summary["end_date"] = expected_dates[-1]
    else:
        summary["start_date"] = None
        summary["end_date"] = None
    return {"summary": summary, "days": days}


async def persist_candles_df(instrument: str, df: pd.DataFrame) -> Dict[str, int]:
    from app.candle_versions import persist_minutes

    saved = await persist_minutes(get_db(), instrument, df, source=df.attrs.get("bar_source", "upstox_historical"))
    return {"candles_added": saved["upserted"], "candles_updated": saved["modified"],
            "total_fetched": len(df)}


async def ingest_yfinance(instrument: str, days: int = 7) -> Dict[str, Any]:
    db = get_db()
    run_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc).isoformat()
    await db.warehouse_runs.insert_one({
        "id": run_id, "instrument": instrument.upper(), "source": "yfinance",
        "started_at": started_at, "status": "running", "days": days,
    })
    try:
        df = fetch_1m(instrument, days=days)
    except Exception as e:
        log.exception("fetch failed")
        await db.warehouse_runs.update_one(
            {"id": run_id},
            {"$set": {"status": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "error": str(e)}},
        )
        return {"run_id": run_id, "status": "failed", "error": str(e)}

    if df.empty:
        await db.warehouse_runs.update_one(
            {"id": run_id},
            {"$set": {"status": "empty", "finished_at": datetime.now(timezone.utc).isoformat(), "candles_added": 0}},
        )
        return {"run_id": run_id, "status": "empty", "candles_added": 0}

    df.attrs["bar_source"] = "yfinance"
    saved = await persist_candles_df(instrument.upper(), df)

    finished_at = datetime.now(timezone.utc).isoformat()
    await db.warehouse_runs.update_one(
        {"id": run_id},
        {"$set": {
            "status": "ok", "finished_at": finished_at,
            "candles_added": saved["candles_added"],
            "candles_updated": saved["candles_updated"],
            "total_fetched": saved["total_fetched"],
        }},
    )
    return {"run_id": run_id, "status": "ok",
            "candles_added": saved["candles_added"],
            "candles_updated": saved["candles_updated"],
            "total_fetched": saved["total_fetched"]}


async def list_runs(limit: int = 50) -> List[Dict[str, Any]]:
    db = get_db()
    cursor = db.warehouse_runs.find({}, {"_id": 0}).sort("started_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def get_coverage() -> Dict[str, Any]:
    """Return per-instrument candle counts, date ranges, day-by-day breakdown."""
    db = get_db()
    out = {}
    pipeline = [
        {"$group": {
            "_id": "$instrument",
            "count": {"$sum": 1},
            "min_ts": {"$min": "$ts"},
            "max_ts": {"$max": "$ts"},
        }},
    ]
    async for doc in db.candles_1m.aggregate(pipeline):
        instrument = doc["_id"]
        if not instrument:
            continue
        # Per-day counts from integrity_hashes
        days_cur = db.integrity_hashes.find({"instrument": instrument}, {"_id": 0, "date": 1, "candle_count": 1, "hash": 1}).sort("date", 1)
        days = await days_cur.to_list(length=2000)
        # Annotate each day with calendar context so the heatmap can skip
        # non-trading days (weekends/holidays) and color short sessions (Muhurat)
        # against the correct expected count instead of a flat 375.
        for day in days:
            iso = str(day.get("date") or "")
            day["is_trading_day"] = is_trading_day(iso)
            day["expected_candles"] = expected_candle_count(iso)
        out[instrument] = {
            "candle_count": doc["count"],
            "min_ts": doc["min_ts"],
            "max_ts": doc["max_ts"],
            "min_datetime": _ms_to_ist(doc["min_ts"]),
            "max_datetime": _ms_to_ist(doc["max_ts"]),
            "days": days,
        }
    return out


async def audit_integrity(
    instrument: str,
    start_ts: Optional[int] = None,
    end_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """Recompute per-day hashes and coverage for a requested instrument/window."""
    instrument = instrument.upper()
    db = get_db()
    q: Dict[str, Any] = {"instrument": instrument}
    if start_ts is not None or end_ts is not None:
        rng: Dict[str, Any] = {}
        if start_ts is not None:
            rng["$gte"] = int(start_ts)
        if end_ts is not None:
            rng["$lte"] = int(end_ts)
        q["ts"] = rng

    audit_fields = {k: 1 for k in ("ts", "open", "high", "low", "close", "volume", "hash_pending")}
    rows = await db.candles_1m.find(q, audit_fields).sort("ts", 1).to_list(length=1000000)
    stored_counts: Dict[str, int] = {}
    computed_hashes: Dict[str, str] = {}
    pending_days: set[str] = set()
    observed_dates: set[str] = set()
    if rows:
        df = pd.DataFrame(rows).sort_values("ts").reset_index(drop=True)
        df["date_str"] = pd.to_datetime(df["ts"], unit="ms", utc=True).dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d")
        stored_counts = {str(k): int(v) for k, v in df.groupby("date_str").size().to_dict().items()}
        computed_hashes = {str(date_str): _hash_day(grp) for date_str, grp in df.groupby("date_str")}
        observed_dates.update(stored_counts.keys())
        if "hash_pending" in df:
            pending_days = set(df.loc[df["hash_pending"].eq(True), "date_str"])

    hash_query: Dict[str, Any] = {"instrument": instrument}
    start_date = _ms_to_ist_date(start_ts).isoformat() if start_ts is not None else None
    end_date = _ms_to_ist_date(end_ts).isoformat() if end_ts is not None else None
    if start_date or end_date:
        date_rng: Dict[str, str] = {}
        if start_date:
            date_rng["$gte"] = start_date
        if end_date:
            date_rng["$lte"] = end_date
        hash_query["date"] = date_rng

    hash_docs = await db.integrity_hashes.find(hash_query, {"_id": 0}).sort("date", 1).to_list(length=5000)
    stored_hashes = {str(d["date"]): d.get("hash") for d in hash_docs if d["date"] not in pending_days}
    observed_dates.update(stored_hashes.keys())

    if start_date and end_date:
        # Holiday-aware expected trading days: skip NSE/BSE holidays and weekends,
        # include gazetted special Saturday sessions. The previous weekday-only
        # generator counted every holiday as a "missing" day and under-reported
        # true coverage.
        expected_dates = trading_days_in_range(start_date, end_date)
    else:
        expected_dates = sorted(observed_dates)

    return summarize_audit_days(
        instrument=instrument,
        expected_dates=expected_dates,
        stored_counts=stored_counts,
        stored_hashes=stored_hashes,
        computed_hashes=computed_hashes,
    )


async def clear_warehouse_data(instrument: Optional[str] = None) -> Dict[str, int]:
    db = get_db()
    q: Dict[str, Any] = {}
    if instrument:
        q["instrument"] = instrument.upper()
    candles = await db.candles_1m.delete_many(q)
    hashes = await db.integrity_hashes.delete_many(q)
    runs = await db.warehouse_runs.delete_many(q)
    return {
        "candles_deleted": int(candles.deleted_count),
        "hashes_deleted": int(hashes.deleted_count),
        "runs_deleted": int(runs.deleted_count),
    }


def _ms_to_ist(ms: int) -> str:
    if not ms:
        return ""
    return pd.Timestamp(ms, unit="ms", tz="UTC").tz_convert("Asia/Kolkata").strftime("%Y-%m-%d %H:%M")


async def load_candles_df(instrument: str, start_ts: Optional[int] = None, end_ts: Optional[int] = None,
                          *, segment: str = SPOT, include_off_session: bool = False) -> pd.DataFrame:
    """Load stored 1-minute candles for an instrument, session-filtered.

    Storage is written straight from the vendor with no session filter, so
    stale-feed artifacts sit in it — bars stamped 23:47 or 00:09. The chart has
    always dropped those (`warehouse_ohlc._regular_session_rows`); this seam did
    not, so the chart and every backtest disagreed about what data exists and
    `precompute_all_indicators` treated 23:47 as a market minute.

    Filtering here rather than at ingest keeps the raw vendor record intact: a
    wrong session rule is then a re-read away from fixed, not an irreversible
    delete. Pass `include_off_session=True` for repair/audit tooling that needs
    to *see* the artifacts.
    """
    db = get_db()
    q: Dict[str, Any] = {"instrument": instrument.upper()}
    if start_ts is not None or end_ts is not None:
        rng: Dict[str, Any] = {}
        if start_ts is not None:
            rng["$gte"] = int(start_ts)
        if end_ts is not None:
            rng["$lte"] = int(end_ts)
        q["ts"] = rng
    # Keep revision history and worker metadata out of legacy price frames.
    projection = {k: 1 for k in ("instrument", "ts", "datetime", "open", "high", "low", "close", "volume")}
    cursor = db.candles_1m.find({**q, "repair_pending_ms": None}, {"_id": 0, **projection}).sort("ts", 1)
    rows = await cursor.to_list(length=200000)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if not include_off_session:
        df = df.loc[session_rows_mask(df, segment)]
    return df.sort_values("ts").reset_index(drop=True)


#: Calendar days of slack used to reach `BASELINE_SESSIONS` trading sessions
#: before a frame starts. 20 NSE sessions span ~29 calendar days; 75 clears even
#: a Diwali-scale holiday cluster with room to spare. Any shortfall that remains
#: is REPORTED on the coverage record rather than silently shrinking the sample.
OPTION_FLOW_CALENDAR_SLACK_DAYS = 75

#: Sessions per `$or` batch when fetching ATM option bars. Each clause pins one
#: session's exact contract identity, so the query stays on the
#: (underlying, expiry_date, strike, side, ts) index instead of scanning a
#: strike range that would pull most of the collection for a long backtest.
OPTION_FLOW_QUERY_BATCH = 40


async def _fetch_option_flow_sources(
    db: Any, df: pd.DataFrame, instrument: str, *, lo: int, hi: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Fetch ATM option bars and build the per-bar flow rows.

    The query window deliberately reaches `BASELINE_SESSIONS` sessions BEFORE
    the frame's first bar. That independence from the frame is the entire point:
    `deployment_evaluator` clamps the live window to 1,000 bars (under three
    sessions), so a baseline taken from the frame would be computed over full
    history in a backtest and over three sessions live — a different number in
    each path, with both looking healthy. See `app.option_flow`, note 1.

    Bars are selected by IDENTITY — underlying + expiry_date + strike + side +
    ts. Never by token: `option_contracts` stores a three-part `instrument_key`
    for expired contracts while `options_1m` stores a two-part one, and
    `contract_key` is present on only ~10% of bars, so a token query returns
    zero rows and looks exactly like an empty warehouse (deliverable §11.1).
    """
    from app.instruments import UNDERLYING_META
    from app.option_flow import (BASELINE_SESSIONS, MIN_BASELINE_SESSIONS,
                                 atm_strike, build_option_flow_rows,
                                 first_close_by_session,
                                 nearest_upcoming_expiry, session_date_of)

    inst = str(instrument).upper()
    step = int((UNDERLYING_META.get(inst) or {}).get("strike_step") or 50)
    frame_start_session = session_date_of(lo)
    span_start = lo - OPTION_FLOW_CALENDAR_SLACK_DAYS * 86_400_000

    # Index point lookups for the actual opening candle prevent a pre-open
    # artifact or a late first observation from selecting a different strike.
    # Short special sessions retain their first observed bar (variable hours).
    first_day = datetime.fromtimestamp(span_start / 1000, IST_TZ).date()
    last_day = datetime.fromtimestamp(hi / 1000, IST_TZ).date()
    opens, special = [], []
    for offset in range((last_day - first_day).days + 1):
        day = first_day + timedelta(days=offset)
        midnight = int(datetime.combine(day, datetime.min.time(), IST_TZ).timestamp() * 1000)
        if day.isoformat() in MUHURAT_SESSIONS:
            special.append({'ts': {'$gte': midnight, '$lt': min(midnight + 86_400_000, hi + 1)}})
        elif span_start <= midnight + SESSION_OPEN_MIN * 60_000 <= hi:
            opens.append(midnight + SESSION_OPEN_MIN * 60_000)
    spot_rows = await db.candles_1m.find(
        {"instrument": inst, "$or": [{"ts": {"$in": opens}}, *special]},
        {"_id": 0, "ts": 1, "close": 1},
    ).sort("ts", 1).to_list(length=2_000_000)
    spot_rows = [r for r in spot_rows if int(r.get("ts") or 0) <= hi]

    all_sessions = sorted({s for s in (session_date_of(r.get("ts")) for r in spot_rows) if s})
    prior = [s for s in all_sessions if frame_start_session and s < frame_start_session]
    baseline = prior[-BASELINE_SESSIONS:]
    frame_sessions = [s for s in all_sessions
                      if not frame_start_session or s >= frame_start_session]
    wanted = sorted(set(baseline) | set(frame_sessions))

    # Trim the spot rows to the sessions actually in play, so a long slack
    # window does not drag an unbounded prefix into the pure builder.
    keep = set(wanted)
    spot_rows = [r for r in spot_rows if session_date_of(r.get("ts")) in keep]

    # 2. Expiry calendar, from the contract master.
    expiries = sorted({
        str(e) for e in await db.option_contracts.distinct(
            "expiry_date", {"underlying": inst}) if e
    })

    # 3. One `$or` clause per session, pinning that session's ATM identity.
    #    The anchor comes from `option_flow.first_close_by_session` — the SAME
    #    function the pure builder uses to decide which contract a session
    #    watched. A second copy here would be two implementations of one rule,
    #    and the query would eventually fetch a different contract than the
    #    builder then looked for: zero matched rows, wearing the face of an
    #    empty warehouse.
    first_close = first_close_by_session(spot_rows)

    clauses: List[Dict[str, Any]] = []
    for s in wanted:
        close = first_close.get(s)
        expiry = nearest_upcoming_expiry(s, expiries)
        if close is None or expiry is None:
            continue
        day_start = int(datetime.strptime(s, "%Y-%m-%d")
                        .replace(tzinfo=IST_TZ).timestamp() * 1000)
        clauses.append({
            "expiry_date": expiry,
            "strike": float(atm_strike(close, step)),
            "ts": {"$gte": day_start, "$lt": day_start + 86_400_000},
        })

    option_rows: List[Dict[str, Any]] = []
    for i in range(0, len(clauses), OPTION_FLOW_QUERY_BATCH):
        batch = clauses[i:i + OPTION_FLOW_QUERY_BATCH]
        if not batch:
            continue
        rows = await db.options_1m.find(
            {"underlying": inst, "$or": batch},
            {"_id": 0, "ts": 1, "side": 1, "strike": 1, "expiry_date": 1,
             "volume": 1, "oi": 1},
        ).sort("ts", 1).to_list(length=2_000_000)
        option_rows.extend(rows)

    frame_ts = [int(t) for t in pd.to_numeric(df["ts"], errors="coerce").dropna()]
    rows, diag = await asyncio.to_thread(build_option_flow_rows,
        spot_rows=spot_rows, option_rows=option_rows, expiries=expiries,
        strike_step=step, frame_ts=frame_ts,
    )
    # Name the sessions inside the frame that produced NO ATM option bar at all.
    # `attach_data_columns` can only attribute a gap to a session when the frame
    # carries a `session_date` column, and a raw `candles_1m` frame does not — so
    # a whole missing session would otherwise surface as "97.50%, 0 sessions
    # missing", which reads like scattered thin minutes rather than one absent
    # day. The fetch knows exactly which sessions came back empty; it says so.
    # (Measured: 2026-08-27 has 375 spot bars and zero option bars at any strike.)
    got: Dict[str, int] = {}
    for r in rows:
        s = session_date_of(r.get("ts"))
        if s is None:
            continue
        got.setdefault(s, 0)
        if r.get("ce_volume") == r.get("ce_volume") or r.get("pe_volume") == r.get("pe_volume"):
            got[s] += 1
    diag["sessions_without_option_data"] = sorted(s for s, n in got.items() if n == 0)[:50]
    diag["sessions_without_option_data_count"] = sum(1 for n in got.values() if n == 0)
    diag["baseline_sessions_available"] = len(baseline)
    diag["baseline_sessions_wanted"] = BASELINE_SESSIONS
    # A short baseline is a REAL state (a fresh install, a newly ingested
    # instrument, an early backfill). It degrades the column — the pure builder
    # already returns NaN below MIN_BASELINE_SESSIONS — but it must never do so
    # invisibly, so it rides out on the coverage record and into the log.
    diag["baseline_shortfall"] = len(baseline) < BASELINE_SESSIONS
    diag["baseline_below_minimum"] = len(baseline) < MIN_BASELINE_SESSIONS
    return rows, diag


async def load_option_flow_frame(db, instrument: str, timestamps: list[int]) -> pd.DataFrame:
    """Exact spot timestamps, with the same ATM identities and baselines as a backtest."""
    frame = pd.DataFrame({'ts': timestamps})
    if frame.empty:
        return frame
    rows, _ = await _fetch_option_flow_sources(db, frame, instrument, lo=min(timestamps), hi=max(timestamps))
    return pd.DataFrame(rows)


async def attach_required_data(df: pd.DataFrame, required: Any,
                               *, db: Any = None, instrument: Any = None) -> tuple:
    """Join a strategy's declared `required_data` columns onto `df`, as-of each
    bar's own ts. Returns (df, coverage).

    THE seam that makes warehouse-backed series readable by a strategy AT
    DECISION TIME rather than only as a post-hoc trade tag. Call it on the RAW
    frame, right after `load_candles_df` and BEFORE indicator enrichment:
    `precompute_all_indicators`, `enrich_with_cache` and `materialize_features`
    all copy-and-add, so an extra raw column flows through every path untouched
    and — importantly — is neutral to the optimizer's indicator-param cache key.

    Two source kinds today, joined identically and reported identically:

    * `SOURCE_CANDLES` — an AUX instrument in `candles_1m` (India VIX).
    * `SOURCE_OPTION_FLOW` — the ATM CE/PE legs in `options_1m`, whose 20-session
      baseline is computed over a window this function chooses, NOT over the
      frame it is handed. `instrument` names the underlying; it falls back to the
      frame's own `instrument` column and is a hard error if neither resolves,
      because an all-NaN column is indistinguishable from an empty warehouse.

    No declaration => returns the frame unchanged, so every existing strategy
    stays byte-identical. The heavy lifting (and the causality guarantee) lives
    in the pure `app.data_columns` / `app.option_flow`; this does only the I/O.
    """
    from app.data_columns import (SOURCE_OPTION_FLOW, DataColumnError,
                                  attach_data_columns, resolve_data_columns)

    specs = resolve_data_columns(list(required or ()))
    if not specs or df is None or df.empty or "ts" not in df.columns:
        return df, {}

    db = db if db is not None else get_db()
    lo = int(pd.to_numeric(df["ts"], errors="coerce").min())
    hi = int(pd.to_numeric(df["ts"], errors="coerce").max())

    sources: Dict[str, List[Dict[str, Any]]] = {}
    extra: Dict[str, Dict[str, Any]] = {}

    flow_specs = [s for s in specs if s.source_kind == SOURCE_OPTION_FLOW]
    if flow_specs:
        resolved = instrument
        if not resolved and "instrument" in df.columns:
            vals = [str(v).upper() for v in df["instrument"].dropna().unique()]
            resolved = vals[0] if len(vals) == 1 else None
        if not resolved:
            raise DataColumnError(
                "option_flow_instrument_unresolved",
                name=flow_specs[0].name,
                available=[s.name for s in specs],
            )
        flow_rows, diag = await _fetch_option_flow_sources(
            db, df, str(resolved), lo=lo, hi=hi)
        # One row list serves every declared flow column; each spec picks its own
        # field out of it via `source_field`.
        for spec in flow_specs:
            sources[spec.name] = flow_rows
            extra[spec.column] = {
                k: diag[k] for k in
                ("baseline_sessions_available", "baseline_sessions_wanted",
                 "baseline_shortfall", "baseline_below_minimum",
                 "sessions_without_option_data",
                 "sessions_without_option_data_count") if k in diag
            }

    for spec in (s for s in specs if s.source_kind != SOURCE_OPTION_FLOW):
        rows = await db.candles_1m.find(
            {"instrument": spec.instrument,
             "ts": {"$gte": lo - int(spec.max_staleness_ms)}},
            {"_id": 0, "ts": 1, spec.source_field: 1},
        ).sort("ts", 1).to_list(length=500000)
        # Upper bound filtered in Python, not via $lte: the repo's in-memory test
        # fakes implement only $gte/$gt/$exists (same reason app.deployment_
        # evaluator._resolve_vix_asof does this). Real Mongo would accept $lte.
        # NOTE this trim is a MEMORY bound, not the causality guarantee. Every bar
        # is <= hi by construction, and asof_series only ever looks backward, so a
        # post-window print could never be selected even if it were left in. A
        # mutation run confirmed removing this line changes no observable result —
        # do not mistake it for the thing that prevents lookahead.
        sources[spec.name] = [r for r in rows if int(r.get("ts") or 0) <= hi]

    out, coverage = attach_data_columns(df, specs, sources)
    for col, info in coverage.items():
        info.update(extra.get(col) or {})
    # Degrade LOUDLY. A partially-covered column is the exact failure mode that
    # made the old vix_boost_threshold knob worthless: a strategy scoring zero
    # on the missing bars looks identical to one scoring zero on real data.
    for col, info in coverage.items():
        if info.get("coverage_pct", 0.0) < 100.0:
            log.warning(
                "data column %r covers only %.2f%% of this window (%d/%d bars, "
                "%d session(s) missing) — any rule reading it is INERT on the rest",
                col, info.get("coverage_pct", 0.0), info.get("present", 0),
                info.get("bars", 0), info.get("sessions_missing_count", 0),
            )
        if info.get("sessions_without_option_data_count"):
            log.warning(
                "data column %r: %d session(s) in this window have NO ATM option "
                "bar at all (%s) — that is an ingestion gap, not thin trading",
                col, info["sessions_without_option_data_count"],
                ", ".join(info.get("sessions_without_option_data") or []) or "?",
            )
        if info.get("baseline_shortfall"):
            log.warning(
                "data column %r had only %d of %d baseline sessions available — "
                "its causal distribution is %s",
                col, info.get("baseline_sessions_available", 0),
                info.get("baseline_sessions_wanted", 0),
                "UNAVAILABLE (all NaN)" if info.get("baseline_below_minimum")
                else "computed from a shorter history than intended",
            )
    return out, coverage


async def candle_sample(instrument: str, limit: int = 200) -> List[Dict[str, Any]]:
    """Return latest N candles for the price chart preview."""
    db = get_db()
    cursor = db.candles_1m.find({"instrument": instrument.upper()}, {"_id": 0}).sort("ts", -1).limit(limit)
    rows = await cursor.to_list(length=limit)
    rows.reverse()
    return rows
