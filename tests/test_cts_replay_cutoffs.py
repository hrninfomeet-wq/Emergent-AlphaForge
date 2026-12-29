"""Contract-specific replay boundaries. All option candles and order books here are synthetic."""
from pathlib import Path
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.option_backtest import preflight_trade_pairs, simulate_paired_option_trades
from app.option_engine.config import Session
from app.option_engine.lab import replay
from app.option_engine.sample import sample
from app.option_engine.tick_levels import Track, scope
from app.premium_momentum_backtest import run_premium_momentum_backtest


NIFTY = Session("NIFTY", "2026-12-29")
SENSEX = Session("SENSEX", "2026-12-24")
LEGACY = Session("NIFTY", "2026-12-01")


def _series(s, expiry, prices):
    term = dict(instrument_key=s.study.segment + "|123", side="CE", strike=25100, expiry_date=expiry, lot_size=10)
    candles = pd.DataFrame([dict(term, ts=s.at(m), close=p, low=p, high=p) for m, p in prices])
    return term, candles


def _paired(s, expiry, prices, entry=925, exit=930, **kwargs):
    term, candles = _series(s, expiry, prices)
    trade = dict(direction="CE", entry_ts=s.at(entry), exit_ts=s.at(exit), entry_price=25100, exit_price=25274.85)
    return simulate_paired_option_trades(
        spot_trades=[trade], contracts=[term], option_candles=candles,
        underlying=s.symbol, moneyness="atm", fixed_expiry_date=expiry, **kwargs,
    )


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("minute", [929, 930, 931])
def test_paired_bar_close_decisions_cannot_sell_on_stale_or_late_option_bars(s, minute):
    # The signal bar labelled 15:29 first becomes knowable at 15:30.
    prices = [(925, 100), (928, 95), (930, 200)]
    result = _paired(s, s.day, prices, exit=minute)
    assert result["coverage"]["missing_exit_candle"] == 1
    assert result["metrics"]["paired_trade_count"] == 0
    assert result["trades"][0]["miss_reason"].startswith("contract_closed_at_exit")
    assert not preflight_trade_pairs(
        [s.at(m) for m, _ in prices], s.at(925), s.at(minute), 120000, 180000, index_expiry=s.day,
    )


def test_paired_no_entry_at_close_or_on_expired_series():
    for expiry in [NIFTY.day, "2026-12-22"]:
        result = _paired(NIFTY, expiry, [(929, 100), (930, 110)], entry=929)
        assert result["coverage"]["missing_entry_candle"] == 1
        assert result["trades"][0]["miss_reason"].startswith("contract_closed_at_entry")


def test_undated_premium_cannot_be_assumed_to_trade_through_expiry():
    result = _paired(NIFTY, None, [(925, 100), (930, 200)])
    assert result["coverage"]["missing_contract"] == 1
    assert result["metrics"]["paired_trade_count"] == 0


def test_older_end_stamp_cannot_make_a_post_cutoff_artifact_knowable_earlier():
    from app.option_backtest import _candle_at_or_before
    rows = pd.DataFrame([dict(ts=NIFTY.at(930), bar_end_ts=NIFTY.at(929), close=200)])
    assert _candle_at_or_before(rows, NIFTY.at(928), 180000) is None


@pytest.mark.parametrize("s,expiry,minute", [
    (NIFTY, NIFTY.day, 928),
    (SENSEX, "2026-12-31", 943),
    (LEGACY, LEGACY.day, 932),
])
def test_paired_keeps_tradable_premiums_and_earlier_regime(s, expiry, minute):
    result = _paired(s, expiry, [(925, 100), (minute, 103)], exit=minute)
    assert result["trades"][0]["raw_exit_option_price"] == 103
    assert preflight_trade_pairs([s.at(925), s.at(minute)], s.at(925), s.at(minute), 0, 0, index_expiry=expiry)


def test_paired_later_expiry_cannot_extend_beyond_segment_close():
    result = _paired(NIFTY, "2027-01-05", [(925, 100), (945, 200)], exit=945)
    assert result["coverage"]["missing_exit_candle"] == 1


def test_standing_order_can_hit_during_last_minute_but_no_later():
    params = dict(exit_mode="option_levels", option_stop_pts=20)
    hit = _paired(NIFTY, NIFTY.day, [(925, 100), (929, 75), (930, 50)], exit=934, **params)
    assert hit["trades"][0]["option_exit_reason"] == "OPTION_STOP"
    assert hit["trades"][0]["option_exit_ts"] == NIFTY.at(929)
    missed = _paired(NIFTY, NIFTY.day, [(925, 100), (929, 100), (930, 50)], **params)
    assert missed["coverage"]["missing_exit_candle"] == 1


@pytest.mark.parametrize("s,expiry,last", [
    (NIFTY, NIFTY.day, 929),
    (SENSEX, SENSEX.day, 929),
    (SENSEX, "2026-12-31", 944),
])
def test_premium_native_walk_only_uses_premiums_traded_in_contract_session(s, expiry, last):
    # Scheduled end-of-session liquidation uses the final tradable minute.
    # A provider artifact at the cutoff cannot trigger a new target or loss.
    prices = [(925, 100), (926, 110), (last, 113), (last + 1, 2)]
    term, candles = _series(s, expiry, prices)
    spot = pd.DataFrame([dict(ts=s.at(m), ist_time=f"{m//60:02d}:{m%60:02d}", close=25100,
                              session_date=s.day) for m, _ in prices])
    result = run_premium_momentum_backtest(
        spot_df=spot, option_candles=candles, contracts=[term], instrument=s.symbol,
        params=dict(reference_time="15:25", side="ce", moneyness="atm", momentum_pts=5, stop_pts=10),
    )
    assert len(result["trades"]) == 1
    assert result["trades"][0]["exit_ts"] == s.at(last)
    assert result["trades"][0]["exit_premium"] == 113


def test_astra_late_exit_book_cannot_fill_expired_leg_but_later_leg_can_sell():
    tape = sample()
    s = Session("NIFTY", tape["session"])
    events = [e for e in tape["events"] if e["decision_ms"] <= s.at(565) + 10500]
    # Both legs were bought and a time exit armed. Only the later series
    # is still tradable when the delayed book arrives.
    events.append(dict(kind="timer", decision_ms=s.at(918)))
    for e in [r for r in events if r["kind"] == "quote"]:
        late = {k: dict(b, quote_ms=s.at(930) - 1, received_ms=s.at(930)) for k, b in e["books"].items()}
        events.append(dict(kind="quote", symbol=e["symbol"], decision_ms=s.at(930), books=late))
    out = replay(dict(tape, events=events))
    assert out["summary"]["filled"] == 2
    assert out["summary"]["open"] == 1
    assert [r["symbol"] for r in out["receipts"] if r["kind"] == "exit"] == ["SENSEX"]


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
def test_astra_queued_bid_cannot_become_a_new_stop_observation_at_close(s):
    token = s.study.segment + "|123"
    signal = dict(id="one", signal_id="one", kind="signal", session=s.day, symbol=s.symbol, strategy="S5",
                  mode="strict", instrument_key=token, contract_key=token + "|" + s.day, strike=25100, side="CE",
                  premium=100, expiry=s.day, decision_ms=s.at(590),
                  plan=dict(entry=100, stop=80, tick_paise=5, targets=[]))
    track = Track(scope(s, signal), signal["decision_ms"])
    end = s.at(930)
    track.apply(dict(quote_ms=end-4, received_ms=end-3, bid_paise=10100), end-2)
    track.apply(dict(quote_ms=end-2, received_ms=end-1, bid_paise=5000), end)
    view = track.view(end)
    assert view["status"] == "CLOSED"
    assert view["samples"] == 1 and not view["events"]


@pytest.mark.asyncio
async def test_warehouse_late_bars_cannot_replace_missing_trading_minutes():
    from uuid import uuid4
    from tests import disposable_mongo_url
    from motor.motor_asyncio import AsyncIOMotorClient
    from app.option_coverage import get_option_coverage
    from app.option_data_audit import audit_option_data

    client = AsyncIOMotorClient(disposable_mongo_url(), serverSelectionTimeoutMS=2000)
    db = client["tmp_cts_" + uuid4().hex]
    try:
        s = NIFTY
        rows = []
        for token, expiry, stop in [("123", s.day, 930), ("456", "2027-01-05", 945)]:
            term = dict(underlying=s.symbol, instrument_key="NSE_FO|" + token, expiry_date=expiry)
            await db.option_contracts.insert_one(dict(term))
            # The expiring series is missing its last real bar. The later
            # series is complete. Both include an invalid print at the cutoff.
            rows += [dict(term, ts=s.at(m)) for m in range(555, stop + 1) if token == "456" or m != 929]
        await db.options_1m.insert_many(rows)
        heatmap = (await get_option_coverage(db))[s.symbol]["days"][0]
        assert heatmap["expected_candles_for_stored_contracts"] == 375 + 390
        assert heatmap["candles"] == 374 + 390
        assert heatmap["complete_contracts"] == 1
        audit = await audit_option_data(db, underlying=s.symbol, start_ts=s.at(0), end_ts=s.at(1439))
        assert audit["summary"]["stored_candles"] == 374 + 390
        assert [item["status"] for item in audit["items"]] == ["incomplete", "ok"]
    finally:
        await client.drop_database(db.name)
        client.close()
