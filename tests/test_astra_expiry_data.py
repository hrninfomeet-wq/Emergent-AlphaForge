"""Shared expiry reads against in-memory Upstox rows and the real strategy reducers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.option_engine.config import GRACE_MS, OPEN
from app.option_engine.expiry_data import VIX, frames
from app.option_engine.market import MarketCut
from app.option_engine.strategies.expiry import FILTER, START, evaluate
from app.upstox_stream import normalize_feed_response
from tests.test_astra_expiry import NIFTY, SENSEX, expiry_frames


class Ticks:
    def __init__(self, rows):
        self.rows, self.reads = rows, []

    def find(self, query, fields):
        self.reads.append(query)
        rows = [
            r
            for r in self.rows
            if r["instrument_key"] in query["instrument_key"]["$in"]
            and query["ingest_ts"]["$gte"] <= r["ingest_ts"] <= query["ingest_ts"]["$lte"]
        ]
        return SimpleNamespace(to_list=AsyncMock(return_value=rows))


def _cut(s, minute, frame, *, timed_oi=True):
    end = s.at(minute)
    now = end + GRACE_MS
    spot = frame["spot_paise"]
    terms = [dict(t, symbol=s.symbol, expiry=s.day, strike=t["strike_paise"] // 100) for t in frame["terms"]]

    def tick(key, when, price, book=None):
        surface = dict(ltpc=dict(ltt=when - 200, ltp=price))
        if book:
            depth = dict(
                bidP=book["bid_paise"] / 100,
                askP=book["ask_paise"] / 100,
                bidQ=book["bid_qty"],
                askQ=book["ask_qty"],
            )
            surface.update(marketLevel=dict(bidAskQuote=[depth]), oi=book["oi"])
        feed = {"fullFeed": {"marketFF" if book else "indexFF": surface}}
        if book and timed_oi:
            surface["oi_ms"] = when - 2000  # Supplemental provider evidence in the positive fixture only.
        (row,) = normalize_feed_response(dict(currentTs=when - 100, feeds={key: feed}))
        return dict(row, ingest_ts=when, initial_snapshot=False)

    ticks = [tick(s.index_key, now, spot / 100), tick(VIX, now, 15), tick(VIX, s.at(FILTER), 15)]
    for cid, book in frame["books"].items():
        ticks.append(tick(cid.rsplit("|", 1)[0], now, 500, book))

    index = (
        [
            dict(
                key=s.index_key,
                end_ms=s.at(i),
                received_ms=s.at(i) + 500,
                final=True,
                open=spot,
                high=spot + (500 if i <= FILTER else 50000),
                low=spot - 500,
                close=spot,
            )
            for i in range(OPEN + 1, START + 1)
        ]
        if minute == START
        else []
    )
    options = {
        key: [
            dict(
                key=key,
                end_ms=end,
                received_ms=bar["received_ms"],
                final=True,
                volume=bar["volume"],
                **{k: bar[k + "_paise"] for k in ("open", "high", "low", "close")}
            )
        ]
        for key, bar in frame["bars"].items()
    }
    return SimpleNamespace(
        s=s,
        minute=minute,
        end=end,
        now=now,
        terms=terms,
        master_ms=s.at(OPEN),
        expiry=s.day,
        db=SimpleNamespace(ticks=Ticks(ticks)),
        cache={},
        spot_bars=AsyncMock(return_value=index),
        option_bars=AsyncMock(return_value=options),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("name,side,result", [("S3", "CE", "VOLUME_CLOSE"), ("S4", "PE", "VOLUME_SURGE")])
async def test_shared_expiry_frames_drive_unmodified_reducers(s, name, side, result):
    states = {}
    for minute, fixture in expiry_frames(s, name, side).items():
        cut = _cut(s, minute, fixture)
        both = await frames(cut, states)
        frame = both[name]
        assert frame["variant"] == "close" and "tape" not in frame
        if minute == START:
            assert both["S3"] is both["S4"]
            assert len(cut.db.ticks.reads) == 2  # One current read and one 13:55 VIX read.
            assert frame["opening"]["high_paise"] == fixture["spot_paise"] + 500
            cut.spot_bars.assert_awaited_once()
            cut.option_bars.assert_not_awaited()
        else:
            assert len(cut.db.ticks.reads) == 1
            cut.option_bars.assert_awaited_once_with(sorted(fixture["bars"]), start=minute - 1)
        assert frame["expiry_ms"] == s.at(930)
        state = states[name] = evaluate(name, s, minute, cut.expiry, frame, states.get(name, {}))
    assert state["reason"] == result and state["candidate"]["side"] == side
    if name == "S4":
        assert state["greeks"]["conservative_ratio"] >= 1.2


@pytest.mark.asyncio
async def test_no_greek_promotion_without_actual_oi_update_time():
    prior = {}
    for minute, fixture in expiry_frames(NIFTY, "S4").items():
        cut = _cut(NIFTY, minute, fixture, timed_oi=False)
        frame = (await frames(cut, {"S4": prior}))["S4"]
        prior = evaluate("S4", NIFTY, minute, cut.expiry, frame, prior)
    assert prior["reason"] == "UNVERIFIED_OI"
    assert "candidate" not in prior and "greeks" not in prior


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault,reason",
    [
        ("other_day", "NOT_EXPIRY_DAY"),
        ("late_start", "EXPIRY_SEQUENCE_GAP"),
        ("unknown_tick", "UNKNOWN_TICK_SIZE"),
        ("missing_minute", "INCOMPLETE_OPENING"),
        ("missing_anchor", "STALE_VIX"),
        ("future", "STALE_SPOT"),
        ("snapshot", "STALE_SPOT"),
        ("tied", "STALE_SPOT"),
        ("reordered", "STALE_SPOT"),
        ("changed_expiry", "INCOMPLETE_SCAN"),
        ("inferred", "STALE_SPOT"),
        ("unavailable", "EXPIRY_READ_UNAVAILABLE"),
        ("late_book", "STALE_BOOK"),
        ("vix_above", "VIX_VETO"),
    ],
)
async def test_expiry_evidence_fails_closed(fault, reason):
    s = NIFTY
    cut = _cut(s, START, expiry_frames(s)[START])
    ticks = cut.db.ticks.rows
    if fault == "other_day":
        cut.expiry = "2026-12-29"
    elif fault == "late_start":
        cut.minute = START + 1
    elif fault == "unknown_tick":
        cut.terms[0]["tick_paise"] = 0
    elif fault == "missing_minute":
        cut.spot_bars.return_value.pop(12)
    elif fault == "missing_anchor":
        ticks[2]["ingest_ts"] += 1
    elif fault == "future":
        ticks[0]["ingest_ts"] += 1
    elif fault == "snapshot":
        ticks[0]["initial_snapshot"] = True
    elif fault == "inferred":
        ticks[0]["inferred_clock"] = True
    elif fault == "tied":
        ticks.append(dict(ticks[0], last_price=10))
    elif fault == "reordered":
        ticks.append(dict(ticks[0], received_ts=cut.now - 15, ingest_ts=cut.now - 10))
    elif fault == "unavailable":
        cut.spot_bars.side_effect = TimeoutError()
    elif fault == "changed_expiry":
        ticks[-1]["expiry_date"] = "2026-12-29"
    elif fault == "late_book":
        ticks[-1].update(ts=cut.now - 2000, received_ts=cut.now - 1001)
    elif fault == "vix_above":
        ticks[1]["last_price"] = 15.5001
    frame = (await frames(cut, {}))["S3"]
    got = frame if isinstance(frame, str) else evaluate("S3", s, START, s.day, frame, {})["reason"]
    assert got == reason
    if fault in ("other_day", "late_start", "unknown_tick"):
        assert cut.db.ticks.reads == []


@pytest.mark.asyncio
async def test_s3_gap_does_not_stop_s4_or_repeat_option_reads():
    s = NIFTY
    tape = expiry_frames(s, "S4")
    opening = (await frames(_cut(s, START, tape[START]), {}))["S4"]
    state = evaluate("S4", s, START, s.day, opening, {})
    cut = _cut(s, START + 1, tape[START + 1])
    both = await frames(cut, {"S3": {"reason": "INCOMPLETE_SCAN"}, "S4": state})
    assert both["S3"] == "EXPIRY_SEQUENCE_GAP"
    assert evaluate("S4", s, START + 1, s.day, both["S4"], state)["reason"] == "LOW_ANCHOR_WARMUP"
    cut.option_bars.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "s,name,reason", [(NIFTY, "S3", "NO_CONFIRMED_RECLAIM"), (SENSEX, "S4", "LOW_ANCHOR_WARMUP")]
)
async def test_market_cut_supplies_dated_warehouse_minutes_to_expiry_reducers(s, name, reason):
    def collection(rows):
        cursor = Mock()
        cursor.sort.return_value = cursor
        cursor.to_list = AsyncMock(return_value=rows)
        return SimpleNamespace(find=Mock(return_value=cursor))

    tape = expiry_frames(s, name)
    first = _cut(s, START, tape[START])
    book = dict(
        symbol=s.symbol, session=s.day, expiry=s.day, known_ms=s.at(OPEN), terms=first.terms, future=None
    )
    prices = ("open", "high", "low", "close")
    spot = [
        dict(
            instrument=s.symbol,
            ts=s.at(i),
            bar_status="final",
            available_ms=row["received_ms"],
            **{k: row[k] / 100 for k in prices}
        )
        for i, row in enumerate(first.spot_bars.return_value, OPEN)
    ]
    # A correction known after its own seal must not revise the 13:55 range.
    spot[0].update(bar_history=[spot[0].copy()], high=999999, available_ms=s.at(START))
    first.db.candles_1m = collection(spot)
    cut = MarketCut(first.db, s, START, book)
    frame = (await frames(cut, {}))[name]
    assert frame["opening"]["high_paise"] == tape[START]["spot_paise"] + 500
    assert len(await cut.spot_bars()) == START - OPEN
    first.db.candles_1m.find.assert_called_once()
    state = evaluate(name, s, START, s.day, frame, {})
    assert state["reason"] == "PAIR_PINNED"

    minute = START + 1
    fixture = tape[minute]
    db = _cut(s, minute, fixture).db
    rows = []
    for term in state["pair"].values():
        key = term["contract_key"]
        bar = fixture["bars"][key]
        rows.append(
            dict(
                instrument_key=term["instrument_key"],
                contract_key=key,
                expiry_date=s.day,
                underlying=s.symbol,
                strike=term["strike_paise"] / 100,
                side=term["side"],
                ts=s.at(START),
                bar_end_ts=s.at(minute),
                last_retrieved_at=bar["received_ms"],
                volume=float(bar["volume"]),
                **{k: bar[k + "_paise"] / 100 for k in prices}
            )
        )
    for late in (False, True):
        if late:
            rows[0]["last_retrieved_at"] = s.at(minute) + GRACE_MS + 1
        db.options_1m = collection(rows)
        frame = (await frames(MarketCut(db, s, minute, book), {name: state}))[name]
        db.options_1m.find.assert_called_once_with(
            {
                "contract_key": {"$in": sorted(fixture["bars"])},
                "ts": {"$gte": s.at(START), "$lt": s.at(minute)},
            }
        )
        result = evaluate(name, s, minute, s.day, frame, state)
        assert result["reason"] == ("INCOMPLETE_OPTION_MINUTE" if late else reason)
