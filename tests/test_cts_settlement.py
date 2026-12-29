"""Expiry replay and execution invariants. No accounts, external services or orders."""
import asyncio
from datetime import date, datetime
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest

from app import settlement as s
from app import settlement_store as store
from app.live_marks import index_order_closed, mark_positions
from app.paper_settlement import cash_close, resolve_expired_trade
from app.paper_trading import paper_trade_from_signal
from app.session_spec import IST, index_contract_closed, session_spec
from tests import disposable_mongo_url

DAY = "2026-12-29"
BSE_DAY = "2026-12-24"


def at(clock, day=DAY):
    return int(datetime.fromisoformat(day + "T" + clock).replace(tzinfo=IST).timestamp() * 1000)


def tick(provider, ingest, value=25177.65, key="NSE_INDEX|Nifty 50", persist=False):
    return dict(kind="cts_vwap", provider_ms=provider, ingest_ts=ingest, cts_vwap=value,
                instrument_key=key, persist=persist)


def final():
    return s.final_record("NIFTY", DAY, 25177.65, at("18:00"), "NSE_bhavcopy")


def trade(side="CE"):
    contract = dict(underlying="NIFTY", strike=25100, expiry_date=DAY, side=side,
                    instrument_key="NSE_FO|63787", lot_size=65)
    t = paper_trade_from_signal({"instrument": "NIFTY", "option_contract": contract},
                                entry_price=70, lots=1, at=DAY + "T14:00:00+05:30")
    t["last_price"] = 77.5
    return t


@pytest.fixture(autouse=True)
def empty_book(monkeypatch):
    for key, value in vars(s.SettlementBook()).items():
        monkeypatch.setattr(s.book, key, value)


def test_reference_and_legacy_session_boundaries():
    assert not index_contract_closed(at("15:39", "2026-12-04"), "2026-12-04")
    assert not index_contract_closed(at("15:29:59.999"), DAY)
    assert index_contract_closed(at("15:30"), DAY)
    assert not index_contract_closed(at("15:44:59.999"), "2027-01-05")
    assert index_contract_closed(at("15:45"), "2027-01-05")
    assert session_spec(DAY).in_cas(939) and not session_spec(DAY).in_cas(940)
    assert s.book.reference("NIFTY", DAY, at("15:30"))["trading_closed"]
    assert s.book.reference("NIFTY", "2027-01-05", at("15:31"))["status"] == "not_applicable"
    assert not s.applies("NIFTY", "2026-12-25")
    assert not s.applies("NIFTY", "2026-12-01")
    assert not s.applies("RELIANCE", DAY)


@pytest.mark.asyncio
async def test_feed_is_dated_and_causal_even_on_late_or_repeated_publication():
    t = at("15:00")
    await s.book.ingest([tick(t - 1, t), tick(t, t + 4), tick(t, t + 9, 99999),
                         tick(t + 8, t + 1), tick(t, t + 10, key="NSE_FO|63787")])
    ref = lambda ms: s.book.reference("NIFTY", DAY, ms)
    assert ref(t + 3)["status"] == "missing"
    assert ref(t + 4)["status"] == "indicative" and ref(t + 12)["cts_vwap"] == 25177.65
    assert s.settlement_value(ref(t + 4), 25100, "CE") is None
    assert ref(t + 60_001)["status"] == "missing"
    assert s.book.reference("SENSEX", DAY, t + 4)["cts_vwap"] is None
    close = at("15:30")
    await s.book.ingest([tick(close - 5, close - 1), dict(kind="expiring_index_status",
        segment="NSE_FO", status="NORMAL_CLOSE", updated_ms=close, ingest_ts=close + 40)])
    assert ref(close)["status"] == "missing"
    assert "expiring_index_status" not in ref(close + 39)
    assert ref(close + 40)["expiring_index_status"]["status"] == "NORMAL_CLOSE"
    assert "expiring_index_status" not in s.book.reference("SENSEX", DAY, close + 40)
    assert "expiring_index_status" not in ref(at("15:45"))
    await s.book.ingest([tick(close, close + 80), tick(close, close + 86_400_000)])
    assert ref(close + 80)["status"] == "indicative" and ref(close + 80)["trading_closed"]
    s.book.restore(final())
    assert ref(at("17:59:59.999"))["status"] == "missing"
    assert ref(at("18:00"))["status"] == "final"
    assert ref(close - 1)["status"] == "indicative"
    assert not s.book.pending


@pytest.mark.parametrize("price", [None, 0, -1, "NaN", "Infinity", True])
def test_bad_final_is_not_a_zero(price):
    with pytest.raises(ValueError):
        s.final_record("NIFTY", DAY, price, at("18:00"), "NSE_bhavcopy")


def test_explicit_hold_scenario_cannot_use_future_or_different_expiry():
    from app.option_backtest import replay_expiry_holding
    params = dict(symbol="NIFTY", side="CE", strike=25100, expiry=DAY, entry_premium=70, quantity=65)
    for record in (None, dict(final(), expiry="2026-12-22"), dict(final(), symbol="SENSEX"),
                   dict(final(), status="indicative")):
        assert replay_expiry_holding(**params, official=record, as_of_ms=at("19:00"))["gross_pnl"] is None
    assert replay_expiry_holding(**params, official=final(), as_of_ms=at("17:59"))["cash_value"] is None
    result = replay_expiry_holding(**params, official=final(), as_of_ms=at("18:00"))
    assert result["status"] == "CASH_SETTLED" and result["gross_pnl"] == 497.25
    assert result["cash_value"] == 5047.25 and "exit_price" not in result
    assert result["net_pnl"] == cash_close(trade(), final(), at("18:00"))["net_realized_pnl"]


def test_historical_expiry_payouts():
    # Exchange extracts, not inferred from an index candle or an option close.
    r = final()
    assert s.settlement_value(r, 25100, "CE") == 77.65
    assert s.settlement_value(r, 25100, "PE") == 0
    assert s.settlement_value(r, 25200, "PE") == 22.35
    assert s.settlement_value(r, 25177.65, "CE") == 0
    bse = s.final_record("SENSEX", BSE_DAY, 82141.19, at("19:00", BSE_DAY), "BSE_bhavcopy")
    assert s.settlement_value(bse, 82100, "CE") == 41.19
    with pytest.raises(ValueError):
        s.final_record("SENSEX", BSE_DAY, 82141.19, at("19:00", BSE_DAY), "NSE_bhavcopy")
    with pytest.raises(ValueError):
        s.final_record("NIFTY", DAY, 25177.65, at("15:29"), "NSE_bhavcopy")


def _data(segment, duplicate=""):
    # Selected UDiFF columns. Other expiries have premium settlement prices.
    header = "TradDt,BizDt,Sgmt,Src,FinInstrmTp,TckrSymb,FininstrmActlXpryDt,OptnTp,UndrlygPric,SttlmPric,LastPric,ClsPric\n"
    if segment == "BSE_FO":
        return (header + f"{BSE_DAY},{BSE_DAY},FO,BSE,IDO,SENSEX,{BSE_DAY},CE,82179.20,82141.19,0.05,82179.20\n"
                + f"{BSE_DAY},{BSE_DAY},FO,BSE,IDO,SENSEX,2027-01-07,CE,82179.20,272.15,250,272.15\n").encode()
    stream = BytesIO()
    text = header + f"{DAY},{DAY},FO,NSE,IDO,NIFTY,{DAY},CE,25274.85,25177.65,77.50,67.55\n"
    if duplicate:
        text += f"{DAY},{DAY},FO,NSE,IDO,NIFTY,{DAY},PE,25274.85,{duplicate},0.05,0.30\n"
    with ZipFile(stream, "w") as archive:
        archive.writestr("bhav.csv", text)
    return stream.getvalue()


def test_bhavcopy_needs_actual_expiry_and_unambiguous_index_price():
    bse = _data("BSE_FO")
    assert store.read_bhavcopy(bse, "BSE_FO", BSE_DAY, at("18:00"))[0]["cts_vwap"] == 82141.19
    assert not store.read_bhavcopy(bse, "BSE_FO", DAY, at("18:00"))
    assert store.read_bhavcopy(_data("NSE_FO", "25177.65"), "NSE_FO", DAY, at("18:00")) == [final()]
    with pytest.raises(ValueError):
        store.read_bhavcopy(_data("NSE_FO", "25274.85"), "NSE_FO", DAY, at("18:00"))
    with pytest.raises(ValueError):
        store.read_bhavcopy(b"<html>unavailable</html>", "BSE_FO", BSE_DAY, at("18:00"))


def test_cash_is_not_a_premium_sale_and_otm_is_priced():
    from app.paper_analytics import pnl_series
    closed = cash_close(trade(), final(), at("18:01"))
    assert closed["last_price"] == 77.5
    assert closed["exit_price"] == 77.65 and closed["exit_value"] == 5047.25
    assert closed["realized_pnl"] == 497.25 and closed["charges"]["stt"] == 7.57
    assert closed["raw_exit_price"] is None and closed["events"][-1]["type"] == "SETTLEMENT"
    assert pnl_series(closed)[-1]["pnl"] == 497.25
    worthless = cash_close(trade("PE"), final(), at("18:00"))
    assert worthless["realized_pnl"] == -4550 and worthless["charges"]["stt"] == 0
    costs = dict(enabled=True, brokerage_per_order=20, spread_min_pts=20)
    adjusted = cash_close(dict(trade(), friction=dict(enabled=True, costs=costs)), final(), at("18:00"))
    assert adjusted["charges"]["brokerage"] == 20 and adjusted["exit_spread_pts"] == 0
    assert adjusted["exit_price"] == 77.65 and adjusted["realized_pnl"] == adjusted["net_realized_pnl"]
    with pytest.raises(ValueError):
        cash_close(trade(), final(), at("17:00"))


@pytest.mark.asyncio
async def test_mongo_replay_and_racing_square_off(monkeypatch):
    from motor.motor_asyncio import AsyncIOMotorClient
    from app.paper_analytics import build_account_analytics, per_strategy_stats
    from app.paper_open_positions import build_open_positions
    from app.paper_squareoff import square_off_open_paper_trades
    client = AsyncIOMotorClient(disposable_mongo_url())
    db = client["cts_test_" + uuid4().hex]
    monkeypatch.setattr(store, "now_ms", lambda: at("19:00"))
    try:
        await db.option_contracts.insert_one(dict(underlying="NIFTY", expiry_date=DAY))
        await db.index_settlements.create_index(
            [("symbol", 1), ("expiry", 1), ("status", 1), ("provider_ms", 1)], unique=True)
        await s.book.ingest([tick(at("15:02"), at("15:02:04"), persist=True),
                             tick(at("15:02:05"), at("15:02:06"), 25001, persist=True)])
        await store.flush(db)
        s.book.observations.clear()
        assert not await store.history(db, "NIFTY", at("15:02:03"))
        assert (await store.history(db, "NIFTY", at("15:02:05")))[0]["cts_vwap"] == 25177.65
        t = trade()
        await db.paper_trades.insert_one(dict(t))
        out = await square_off_open_paper_trades(db, now_ist=datetime(2026, 12, 29, 15, 30),
                                                latest_tick_lookup=lambda _: {"last_price": 123})
        assert out[0]["skipped"] == "settlement_pending"
        pending = await db.paper_trades.find_one({"id": t["id"]})
        assert pending["status"] == "OPEN" and pending["unrealized_pnl"] is None
        monkeypatch.setattr(s, "now_ms", lambda: at("17:00"))
        assert build_open_positions([pending], latest_tick_lookup=lambda _: pytest.fail())["open_mtm"] is None
        assert build_account_analytics([], [pending])["account_value_mtm"] is None
        assert per_strategy_stats([pending])[0]["open_mtm"] is None
        await store.save_final(db, final())
        await store.save_final(db, dict(final(), available_at_ms=at("19:00")))
        assert len(await store.history(db, "NIFTY", at("17:00"))) == 1
        assert (await store.history(db, "NIFTY", at("18:01")))[-1] == final()
        outcomes = await asyncio.gather(*(resolve_expired_trade(db, pending, at("18:10")) for _ in range(2)))
        assert sum(r.get("realized_pnl") == 497.25 for r in outcomes) == 1
        assert (await db.paper_trades.find_one({"id": t["id"]}))["status"] == "CLOSED"
    finally:
        await client.drop_database(db.name)
        client.close()


@pytest.mark.asyncio
async def test_legacy_trade_recovery_requires_the_linked_contract():
    from motor.motor_asyncio import AsyncIOMotorClient
    client = AsyncIOMotorClient(disposable_mongo_url())
    db = client["cts_legacy_" + uuid4().hex]
    try:
        t = dict(trade(), signal_id="old", direction="CE", friction={"expiry_iso": DAY})
        terms = t.pop("option_contract")
        await db.paper_trades.insert_one(dict(t))
        await db.signals.insert_one(dict(id="old", paper_trade_id=t["id"], state="ACTIVE",
                                         option_contract=dict(terms, instrument_key="NSE_FO|different")))
        s.book.restore(final())
        blocked = await resolve_expired_trade(db, t, at("18:00"))
        assert blocked["skipped"] == "settlement_terms_unverified"
        assert (await db.paper_trades.find_one({}))["status"] == "OPEN"
        await db.signals.update_one({"id": "old"}, {"$set": {"option_contract.instrument_key": t["instrument_key"]}})
        result = await resolve_expired_trade(db, t, at("18:01"))
        assert result["exit_price"] == 77.65
        assert (await db.paper_trades.find_one({}))["option_contract"] == terms
    finally:
        await client.drop_database(db.name)
        client.close()


@pytest.mark.asyncio
async def test_chain_keeps_spot_atm_option_ltp_and_settlement_separate(monkeypatch):
    from app.chart_options import ChartOptionsService
    from tests.test_chart_options import Catalog, contracts, chain
    key = "NSE_INDEX|Nifty 50"
    async def master(url):
        return dict(status="success", data=[dict(r, expiry=DAY) for r in contracts(key) if r["expiry"] == "2026-11-10"])
    async def fetch(k, expiry):
        data = chain(k, "2026-11-10")
        for r in data["data"]:
            r.update(expiry=DAY)
        return data
    s.book.restore(s.final_record("NIFTY", DAY, 102, at("18:00"), "NSE_bhavcopy"))
    service = ChartOptionsService(catalog=Catalog(), get=master, chain=fetch, clock=lambda: at("18:05") / 1000)
    result = await service.snapshot(key)
    assert result["spot"] == 107 and result["atm_strike"] == 110
    assert result["rows"][0]["ce"]["ltp"] == 0 and result["rows"][0]["ce"]["settlement_value"] == 2
    assert result["rows"][0]["pe"]["settlement_value"] == 0
    monkeypatch.setattr(s, "now_ms", lambda: at("18:05"))
    payload = {"spot": 107, "options": {"expiry": DAY, "chain": [{"strike": 110, "pe_ltp": 7}]}}
    enriched = s.analysis_with_settlement(payload, "NIFTY")
    assert enriched["options"]["chain"][0]["pe_settlement_value"] == 8
    assert payload["options"]["chain"] == [{"strike": 110, "pe_ltp": 7}]


@pytest.mark.asyncio
async def test_broker_send_and_mtm_boundaries_do_not_fake_a_fill(monkeypatch):
    from app.live.broker_protocol import OrderIntent
    from app.live.flattrade_client import FlattradeClient
    monkeypatch.setattr(s, "now_ms", lambda: at("15:30"))
    client = FlattradeClient("test", "test", "test")
    async def never(*args):
        pytest.fail("late order transmitted")
    monkeypatch.setattr(client, "_post", never)
    intent = OrderIntent("test", "B", "LMT", "NFO", "NIFTY29DEC26C25100", 65, 100)
    assert not (await client.place_order(intent)).ok
    assert "index_expiry" not in intent.to_jdata(uid="test", actid="test")
    assert index_order_closed({"tsym": "SENSEX26D2482100CE"}, at("15:30", BSE_DAY))
    assert not index_order_closed({"tsym": "SENSEX26DEC82100CE", "exd": "31-DEC-2026"}, at("15:31", BSE_DAY))
    assert not index_order_closed({"tsym": "RELIANCE29DEC26C1500"}, at("15:31"))
    s.book.restore(final())
    marked = mark_positions([dict(tsym=intent.tsym, netqty=65, lp=77.5, urmtom=25, rpnl=1)],
                            tick_lookup=never, now_ms=at("18:10"), max_age_ms=60000,
                            contract_index={("NIFTY", DAY, 25100, "CE"): "NSE_FO|63787"})
    assert marked["positions"][0]["settlement_value"] == 77.65
    assert marked["day_pnl"] == 26 and marked["tick_keys"] == []


@pytest.mark.asyncio
async def test_expired_greeks_are_not_priced_by_time_floor():
    from app.live.portfolio_greeks import compute_portfolio_greeks
    async def contract(*_):
        return 25100, DAY, True, "63787"
    async def quotes(*_):
        pytest.fail("requested a quote on an expired option")
    result = await compute_portfolio_greeks(
        [dict(tsym="NIFTY29DEC26C25100", exch="NFO", netqty=65)],
        get_quote_fn=quotes, resolve_contract_fn=contract, today=date.fromisoformat(DAY), as_of_ms=at("15:30"))
    assert result["n_computed"] == 0 and result["n_skipped"] == 1


@pytest.mark.asyncio
async def test_conditional_paper_does_not_fill_a_suspended_exit(monkeypatch):
    from tests.conditional_fakes import Clock, Market, MemoryStore, contract, spec
    from app.conditional.broker import PaperGateway
    from app.conditional.engine import ConditionalEngine
    clock = Clock()
    clock.value = at("10:00") / 1000
    db, market = MemoryStore(), Market(clock)
    async def contracts(symbol):
        return [dict(contract(), expiry=DAY)]
    market.contracts = contracts
    engine = ConditionalEngine(db, market, {"paper": PaperGateway()}, now=clock)
    payload = dict(spec(), expiry=DAY)
    with pytest.raises(ValueError, match="square-off"):
        await engine.preview(dict(payload, exits=dict(payload["exits"], square_off="15:30")))
    order = await engine.arm((await engine.preview(payload))["preview_id"])
    market.spot = 25020
    for _ in range(3):
        await engine.cycle()
    assert (await db.get(order["_id"]))["filled_quantity"] == 65
    clock.value = at("15:30") / 1000
    market.premium = 777
    await engine.cycle()
    pending = await db.get(order["_id"])
    assert pending["status"] == "NEEDS_ATTENTION" and len(pending["actions"]) == 1
    s.book.restore(final())
    clock.value = at("18:00") / 1000
    await engine.cycle()
    settled = await db.get(order["_id"])
    assert settled["status"] == "CLOSED" and settled["settlement_value"] == 177.65
    assert settled["settled_quantity"] == 65 and settled["closed_quantity"] == 0
