"""Warehouse-shaped synthetic inputs. No startup, provider or account access."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.chain_snapshot import CHAIN_SOURCE
from app.option_engine.config import GRACE_MS, MINUTE, OPEN, Session
from app.option_engine.directional_data import frames
from app.option_engine.market import MarketCut
from app.option_engine.strategies.directional import evaluate
from app.option_engine.terms import MissingEvidence
from tests.test_astra_directional import NIFTY, SENSEX, scenario


def _collection(rows):
    cursor = Mock()
    cursor.sort.return_value = cursor
    cursor.to_list = AsyncMock(return_value=rows)
    return SimpleNamespace(find=Mock(return_value=cursor), rows=rows)


def _cut(s, minute, source):
    start, end = s.at(OPEN), s.at(minute)
    future = source["future"]
    support = [future["contract_key"], *source.get("basket", {}).get("keys", [])]
    context = dict(
        symbol=s.symbol,
        session=s.day,
        expiry=s.day,
        known_ms=start,
        future=future,
        basket=source.get("basket"),
        cycle=source.get("cycle"),
        volume_mode="minute_delta",
    )
    docs = []
    for key in support:
        for row in source["bars"][key]:
            docs.append(
                dict(
                    instrument=key,
                    ts=row["end_ms"] - MINUTE,
                    available_ms=row["received_ms"],
                    volume=float(row["volume"]),
                    bar_status="final",
                    **{name: row[name] / 100 for name in ("open", "high", "low", "close")},
                )
            )

    def chain(when, slot):
        strikes = {}
        for term in source["terms"]:
            key, strike = term["contract_key"], term["strike"]
            pair = strikes.setdefault(strike, {"strike": strike})
            oi = source.get("oi", {}).get(slot, {}).get(key, {}).get("value")
            pair[term["side"].lower()] = dict(
                instrument_key=term["instrument_key"],
                oi=oi,
                oi_updated_ms=when,
                delta_ms=when,
                delta=term["delta_bps"] / 10_000,
            )
        return dict(
            instrument=s.symbol,
            session_date=s.day,
            expiry_date=s.day,
            requested_expiry_date=s.day,
            source=CHAIN_SOURCE,
            underlying_key=s.index_key,
            captured_at_ms=when,
            received_at_ms=when + 1000,
            strike_count=len(strikes),
            strikes=list(strikes.values()),
        )

    tick = dict(
        source="upstox_ws_v3",
        ts=start,
        ingest_ts=start + 100,
        instrument_key=s.index_key,
        open=source["prior_close"] / 100,
        close_price=source["prior_close"] / 100,
    )
    db = SimpleNamespace(
        ticks=SimpleNamespace(find_one=AsyncMock(return_value=tick)),
        candles_1m=_collection(docs),
        options_1m=_collection([]),
        chain_snapshots=SimpleNamespace(find_one=AsyncMock(return_value=chain(end - 15 * MINUTE, "prior"))),
    )
    terms = [{k: v for k, v in term.items() if not k.startswith("delta")} for term in source["terms"]]
    options = {t["contract_key"]: source["bars"][t["contract_key"]] for t in terms}
    return SimpleNamespace(
        s=s,
        db=db,
        context=context,
        minute=minute,
        end=end,
        now=end + GRACE_MS,
        expiry=s.day,
        master_ms=start,
        terms=terms,
        cache={},
        spot_bars=AsyncMock(return_value=source["bars"][s.index_key]),
        option_bars=AsyncMock(return_value=options),
        chain=AsyncMock(return_value=chain(end, "current")),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("name", ["S1", "S2", "S6"])
async def test_shared_prefix_reaches_unchanged_directional_evaluator(s, side, name):
    state = {}
    for minute, source in scenario(name, s, s.day, side):
        cut = _cut(s, minute, source)
        data = await frames(cut, {name: state})
        frame = data[name]
        assert isinstance(frame, dict), data
        assert frame["received_ms"] == cut.now
        assert (
            frame["bars"][source["future"]["contract_key"]]
            == source["bars"][source["future"]["contract_key"]]
        )
        assert not any("delta_bps" in t for t in cut.terms)
        cut.db.candles_1m.find.assert_called_once()
        for reader in (cut.chain, cut.spot_bars, cut.option_bars):
            reader.assert_awaited_once()
        state = evaluate(name, s, minute, s.day, frame, state)
    assert state["candidate"]["side"] == side
    assert state["candidate"]["contract_key"].endswith("|" + s.day)


def _market_cut(s, minute, source):
    """Use the real market reader over mock Motor cursors, including both chain cuts."""
    stub = _cut(s, minute, source)
    db = stub.db
    book = dict(
        symbol=s.symbol,
        session=s.day,
        expiry=s.day,
        known_ms=stub.master_ms,
        terms=stub.terms,
        future=stub.context["future"],
    )

    def minute_row(row):
        return dict(
            ts=row["end_ms"] - MINUTE,
            volume=float(row["volume"]),
            **{k: row[k] / 100 for k in ("open", "high", "low", "close")},
        )

    index = _collection(
        [
            dict(**minute_row(row), instrument=s.symbol, bar_status="final", available_ms=row["received_ms"])
            for row in source["bars"][s.index_key]
        ]
    )
    supporting = db.candles_1m
    db.candles_1m = SimpleNamespace(
        find=Mock(side_effect=lambda q: (index if q["instrument"] == s.symbol else supporting).find(q))
    )
    rows = [
        dict(
            **minute_row(row),
            **term,
            underlying=s.symbol,
            expiry_date=s.day,
            last_retrieved_at=row["received_ms"],
            bar_end_ts=row["end_ms"],
        )
        for term in stub.terms
        for row in source["bars"][term["contract_key"]]
    ]
    db.options_1m = _collection(rows)
    prior = db.chain_snapshots.find_one.return_value
    db.chain_snapshots.find_one.side_effect = lambda query, sort: (
        prior if query["received_at_ms"]["$lte"] < stub.now else stub.chain.return_value
    )
    return MarketCut(db, s, minute, book, stub.context)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["S1", "S2", "S6"])
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_market_reader_to_directional_candidate(name, s):
    state = {}
    for minute, source in scenario(name, s):
        cut = _market_cut(s, minute, source)
        result = await frames(cut, {name: state})
        assert isinstance(result[name], dict), result[name]
        state = evaluate(name, s, minute, s.day, result[name], state)
        cut.db.options_1m.find.assert_called_once()
        assert cut.db.candles_1m.find.call_count == 2
    assert state["candidate"]["side"] == "CE"


@pytest.mark.asyncio
async def test_support_revision_known_too_late_cannot_change_the_past():
    cut = _cut(NIFTY, *scenario("S1")[-1])
    doc = cut.db.candles_1m.rows[0]
    original = doc.copy()
    doc.update(close=1, available_ms=cut.now, bar_history=[original])
    data = await frames(cut, {})
    key = cut.context["future"]["contract_key"]
    assert data["S1"]["bars"][key][0]["close"] == original["close"] * 100
    del cut.context["volume_mode"]
    doc["volume_mode"] = "minute_delta"
    assert (await frames(cut, {}))["S1"] == "MISSING_FUTURES_PREFIX"


@pytest.mark.asyncio
async def test_nonuniform_ladder_stops_before_fetching_an_unbounded_group():
    cut = _cut(NIFTY, *scenario("S1")[-1])
    cut.terms[-1]["strike"] += 1000
    cut.terms[-2]["strike"] += 1000
    assert set((await frames(cut, {})).values()) == {"INCOMPLETE_LADDER"}
    cut.option_bars.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "damage",
    [
        "wrong_venue",
        "wrong_day",
        "late",
        "late_master",
        "missing_context",
        "future_missing",
        "late_bar",
        "wrong_bar_end",
        "cumulative",
    ],
)
async def test_no_synthetic_future_or_repair(damage):
    cut = _cut(NIFTY, *scenario("S1")[-1])
    if damage == "wrong_venue":
        cut.context["future"]["instrument_key"] = "BSE_FO|123"
    if damage == "wrong_day":
        cut.context["session"] = "2026-12-21"
    if damage == "late":
        cut.context["known_ms"] += 1
    if damage == "late_master":
        cut.master_ms += 1
    if damage == "missing_context":
        cut.context = {}
    if damage == "future_missing":
        cut.db.candles_1m.rows.pop()
    if damage == "late_bar":
        cut.db.candles_1m.rows[0]["available_ms"] += GRACE_MS
    if damage == "wrong_bar_end":
        cut.db.candles_1m.rows[0]["bar_end_ms"] = cut.end
    if damage == "cumulative":
        cut.context["volume_mode"] = "cumulative"
    result = await frames(cut, {})
    assert all(isinstance(reason, str) for reason in result.values())
    cut.option_bars.assert_not_awaited()


@pytest.mark.asyncio
async def test_chain_failure_does_not_block_divergence_and_basket_failure_is_local():
    cut = _cut(NIFTY, *scenario("S6")[-1])
    cut.chain.side_effect = MissingEvidence("NO_CHAIN")
    data = await frames(cut, {})
    assert data["S1"] == data["S2"] == "NO_CHAIN" and isinstance(data["S6"], dict)
    cut.chain.side_effect = None
    cut.context["basket"]["adjusted"] = False
    # Simulate a restricted query returning only the requested future.
    cut.db.candles_1m.rows[:] = cut.db.candles_1m.rows[: cut.minute - OPEN]
    data = await frames(cut, {})
    assert data["S6"] == "MISSING_DATED_BASKET" and isinstance(data["S1"], dict)


@pytest.mark.asyncio
async def test_leg_clocks_never_fall_back_to_capture_or_receipt():
    cut = _cut(NIFTY, *scenario("S2")[-1])
    for pair in cut.chain.return_value["strikes"]:
        for k in ("ce", "pe"):
            del pair[k]["oi_updated_ms"]
            pair[k]["delta_ms"] += 1
    result = await frames(cut, {})
    assert result["S1"] == "MISSING_TIMED_DELTA"
    assert result["S2"] == "MISSING_TIMED_OI"
    cut.db.chain_snapshots.find_one.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["late_prior", "other_expiry", "stale_oi", "identity"])
async def test_previous_chain_uses_its_own_cut_and_contract(damage):
    cut = _cut(NIFTY, *scenario("S2")[-1])
    doc = cut.db.chain_snapshots.find_one.return_value
    if damage == "late_prior":
        doc["received_at_ms"] += GRACE_MS
    elif damage == "other_expiry":
        doc["requested_expiry_date"] = "2026-12-29"
    elif damage == "identity":
        doc["strikes"][0]["ce"]["instrument_key"] = doc["strikes"][0]["pe"]["instrument_key"]
    else:
        for pair in doc["strikes"]:
            for k in ("ce", "pe"):
                pair[k]["oi_updated_ms"] -= 4 * MINUTE + 1
    data = await frames(cut, {})
    assert isinstance(data["S1"], dict)
    assert data["S2"] in ("INVALID_DIRECTIONAL_CHAIN", "CHAIN_IDENTITY_MISMATCH", "MISSING_TIMED_PRIOR_OI")
    call = cut.db.chain_snapshots.find_one.await_args.args[0]
    assert call["received_at_ms"]["$lte"] == cut.now - 15 * MINUTE


@pytest.mark.asyncio
async def test_cycle_history_is_dated_frozen_and_never_backfilled():
    cut = _cut(NIFTY, *scenario("S2")[-1])
    prev = Session(NIFTY.symbol, "2026-12-21")
    term = cut.terms[0]
    key = term["contract_key"]
    cut.context["cycle"].update(previous_expiry="2026-12-18", anchor=prev.day, keys=[key])
    # The option expires the following day. Its prior session closes at 15:45.
    for m in range(OPEN, 945):
        cut.db.options_1m.rows.append(
            dict(
                **term,
                underlying=prev.symbol,
                expiry_date=cut.expiry,
                ts=prev.at(m),
                bar_end_ts=prev.at(m + 1),
                last_retrieved_at=prev.at(m + 1) + 20,
                open=100,
                low=97,
                high=104,
                close=101,
                volume=2,
            )
        )
    result = await frames(cut, {})
    history = result["S2"]["cycle"]["history"][prev.day][key]
    assert len(history) == 390 and history[-1]["close"] == 10100
    cut.db.options_1m.rows[-1]["last_retrieved_at"] += GRACE_MS
    assert (await frames(cut, {}))["S2"] == "OPTION_NOT_AVAILABLE"
