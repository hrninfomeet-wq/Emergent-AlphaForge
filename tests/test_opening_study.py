import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.opening_study import decision, opening_ms, preceding_session, MINUTE
from app.opening_review import evidence, review, sample, quote_comparison, IST
from app.routers.charts import opening_study

DAY = "2026-12-14"
EXPIRY = "2026-12-15"
START = opening_ms(DAY)
REF = {"2026-12-11": {"close": 25000}}


def window(first, last):
    return [dict(ts=START+i*MINUTE, open=first, high=max(first, c)+2, low=min(first, c)-2, close=c)
            for i, c in enumerate([first]*4+[last])]


def observe(first=25075, last=25100, peer=80100, ref=None, expiry=EXPIRY, change=None):
    series = {"NIFTY": window(first, last), "SENSEX": window(80000, peer)}
    if change:
        change(series)
    return decision(DAY, "NIFTY", series, REF if ref is None else ref, expiry)


@pytest.mark.parametrize("first,last,peer,side,regime", [
    (25075, 25125, 80001, "CE", "continuation"),
    (25075, 25030, 79999, "PE", "rejection"),
    (24925, 24900, 79999, "PE", "continuation"),
    (24925, 24950, 80001, "CE", "rejection"),
    (25074, 25090, 80001, None, None),
    (25075, 25077, 80001, None, None),  # touch is not a break
    (25075, 25073, 79999, None, None),
    (25075, 25090, 80000, None, None),
    (25075, 25090, 79999, None, None),
])
def test_direction_and_boundaries(first, last, peer, side, regime):
    obs = observe(first, last, peer)
    assert (obs["side"], obs["regime"]) == (side, regime)
    assert obs["decision_ms"] == START+5*MINUTE
    assert obs["dte"] == 1
    assert preceding_session(DAY) == "2026-12-11"
    if last == 25125:
        assert obs["strike"] == 25150


@pytest.mark.parametrize("change", [
    lambda s: s["NIFTY"].pop(0),
    lambda s: s["SENSEX"].pop(),
    lambda s: s["NIFTY"][0].update(close=float("nan")),
    lambda s: s["SENSEX"][3].update(ts=START),
    lambda s: s["NIFTY"][4].update(bar_status="forming"),
    lambda s: s["NIFTY"][2].update(repair_pending_ms=1),
    lambda s: s["NIFTY"][2].update(bar_end_ms=START),
    lambda s: s["SENSEX"][1].update(low=99999),
])
def test_missing_inputs_do_not_invent_entries(change):
    assert observe(change=change)["side"] is None


def test_missing_previous_session_and_dte():
    assert observe(ref={"2026-12-10": {"close": 24900}})["reason"] == "missing_daily_close"
    assert observe(expiry=None)["side"] is None
    assert observe(expiry=DAY)["dte"] == 0
    assert observe(expiry="2026-12-16")["dte"] == 2
    assert observe(change=lambda s: s["NIFTY"].append({"close": 0})) == observe()


def market(at):
    return dict(quote_ms=at, received_ms=at+50, sampled_ms=at+200, bid=100, ask=101,
                quote_source="upstox_stream", bid_qty=65, ask_qty=65)


def test_quote_gate_rejects_stale_small_or_ambiguous_markets():
    from bson.int64 import Int64
    good = market(START)
    def read(rows):
        return sample(rows, START, START+5000, "ask", 65)
    assert read([good])["price"] == 101
    assert read([{k: Int64(v) if k.endswith("_ms") else v for k, v in good.items()}])["price"] == 101
    for bad in (dict(quote_ms=START-1), dict(quote_ms=START+1000), dict(ask_qty=0),
                dict(ask_qty=64), dict(ask=100), dict(sampled_ms=START+5001),
                dict(quote_source="rest"), dict(bid=float("nan"))):
        assert read([dict(good, **bad)]) is None
    assert read([good, dict(good, ask=102)]) is None
    assert read([dict(good, ask_qty=1), market(START+1)]) is None


def cursor(rows):
    result = Mock()
    result.limit.return_value = result
    result.sort.return_value = result
    result.to_list = AsyncMock(return_value=rows)
    return result


@pytest.mark.asyncio
async def test_reconstruction_reads_only_after_both_clocks_and_pins_exact_contract():
    obs = observe()
    entry = START+6*MINUTE
    db = SimpleNamespace(
        option_contracts=Mock(find=Mock(return_value=cursor([dict(instrument_key="NSE_FO|33", lot_size=65)]))),
        premium_forward_quotes=Mock(find=Mock(side_effect=[cursor([market(entry)]),
                                                            cursor([market(entry+10*MINUTE)])])))
    assert (await quote_comparison(db, obs, entry))["state"] == "waiting"
    db.premium_forward_quotes.find.assert_not_called()
    result = await quote_comparison(db, obs, START+18*MINUTE)
    assert result["state"] == "sampled"
    assert result["net"] == round(-65-result["fees"], 2)
    for call in db.premium_forward_quotes.find.call_args_list:
        q = call.args[0]
        assert (q["instrument_key"], q["expiry"], q["strike"], q["option_type"]) == (
            "NSE_FO|33", EXPIRY, 25100, "CE")


@pytest.mark.asyncio
async def test_closed_prefix_as_of_clock_disallows_later_corrections():
    cutoff = START + 5*MINUTE + 10000
    def get_bars(q, *_):
        rows = window(25075, 25100) if q["instrument"] == "NIFTY" else window(80000, 80100)
        for row in rows:
            row.update(available_ms=cutoff, bar_status="final")
        rows[-1].update(available_ms=cutoff+1)
        return cursor(rows)
    db = SimpleNamespace(candles_1m=Mock(find=get_bars),
        chart_option_context_seeds=Mock(find_one=AsyncMock(return_value={"bars": REF})),
        option_contracts=Mock(find_one=AsyncMock(return_value={"expiry_date": EXPIRY})))
    from app.opening_review import recorded_open
    result = await recorded_open(db, DAY, cutoff+10000)
    assert all(obs["reason"] == "missing_opening_minutes" for obs in result.values())


@pytest.mark.asyncio
async def test_archive_and_early_clock_need_no_database_calls():
    early = datetime(2026, 12, 18, 9, 20, 9, tzinfo=IST)
    assert (await review(None, now=early))["source"] == "waiting"
    data = await review(None, DAY, now=early)
    assert data["research_only"] and data["source"] == "archive"
    assert data["observations"]["SENSEX"]["result"]["state"] == "closed"
    with pytest.raises(ValueError):
        await review(None, "2026-12-21", now=early)
    response = await opening_study(DAY)
    assert response.headers["cache-control"] == "no-store"
    assert json.loads(response.body)["observations"] == data["observations"]


def test_packaged_evidence_reconciles_to_ledger_in_paise():
    import csv
    with (ROOT/"docs/signal-lab/trades.csv").open() as f:
        trades = list(csv.DictReader(f))
    data = evidence()
    for arm in ("follow", "fade", "confirmed", "shock"):
        sized = [r for r in trades if r["strategy"] == arm and r["day"] >= "2026-06-01"]
        stats = data["stats"][f"both/{arm}/all"]["final"]
        assert len(sized) == stats["attempts"]
        assert len([r for r in sized if r["state"] == "closed"]) == stats["closed"]
        assert sum(Decimal(r["net"]) for r in sized if r["net"]) == Decimal(str(stats["net"]))
        assert sum(data["stats"][f"{s}/{arm}/{d}"]["final"]["closed"]
                   for s in ("NIFTY", "SENSEX") for d in range(4)) == stats["closed"]
