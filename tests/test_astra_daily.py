"""Phase N. Two indices, synthetic clock, isolated Mongo and explicit transport doubles."""

import asyncio
import gzip
import json
from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import upstox_client
from app.chain_snapshot import CHAIN_SOURCE
from app.nse_calendar import trading_days_in_range
from app.option_engine import (
    budget, daily, daily_cash, daily_cycle, daily_sources, directional_data, live_view, local_ws,
    manifest, market, market_inputs, observer, preopen_study,
)
from app.option_engine.config import CAPTURES, IST, MINUTE, OPEN, SHARED_JOURNAL, Session, daily_enabled
from app.option_engine.observation_store import report
from app.option_engine.terms import MissingEvidence, stamp
from app.session_spec import OPTIONS, session_spec
from tests.test_astra_daily_cash import _inputs
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_directional_data import _cut
from tests.test_astra_local_matrix import _feed, _push
from tests.test_astra_phase_j_signals import _seed
from tests.test_astra_shared_observer import database

pytestmark = pytest.mark.asyncio
FLAG = "ALPHAFORGE_ASTRA_DAILY_PREP"
DAY = SENSEX.day
N = Session("NIFTY", DAY)
WED = Session("NIFTY", "2026-12-23")
NOW = SENSEX.at(538)


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.delenv(manifest.DIRECTORY, raising=False)
    monkeypatch.setenv("ALPHAFORGE_S5_CURRENT_OBSERVER", "0")
    for setting in ("OBSERVER", "LOCAL_WS", "MARKET_INPUTS", "PREOPEN_STUDY", "LIVE_VIEW", "DAILY_PREP"):
        monkeypatch.setenv("ALPHAFORGE_ASTRA_" + setting, "1")
    assert daily_enabled()


def _prices(s):
    return (25000, 50) if s.symbol == "NIFTY" else (82000, 100)


def _term(s, expiry, token, strike, side):
    key = f"{s.study.segment}|{token}"
    return dict(symbol=s.symbol, strike=strike, strike_paise=strike * 100, tick_paise=5, side=side,
                expiry=expiry, instrument_key=key, contract_key=f"{key}|{expiry}")


async def _book(db, s, expiry):
    price, step = _prices(s)
    terms = [_term(s, expiry, 101 + i, price + (i // 2 - 4) * step, ("CE", "PE")[i % 2]) for i in range(18)]
    future = dict(symbol=s.symbol, instrument_key=s.study.segment + "|999", front=True,
                  contract_key=s.study.segment + "|999|" + expiry, expiry=expiry)
    book = dict(_id=f"market-v1:{s.symbol}:{s.day}", symbol=s.symbol, session=s.day,
                expiry=expiry, known_ms=s.at(530), terms=terms, future=future)
    await db[market.BOOKS].insert_one(book)
    return book


async def _prior(db, s, previous, expiry):
    sessions = trading_days_in_range(previous, s.day)[:-1]
    for day in sessions:
        request = previous if day == previous else expiry
        prior = Session(s.symbol, day)
        await db.chain_snapshots.insert_one(dict(
            instrument=s.symbol, underlying_key=s.index_key, source=CHAIN_SOURCE,
            session_date=day, captured_at_ms=prior.at(570), received_at_ms=prior.at(570) + 200,
            requested_expiry_date=request, expiry_date=request, strike_count=100,
        ))
    await db.candles_1m.insert_one(dict(instrument=s.symbol, ts=prior.at(929), bar_status="final",
                                         available_ms=prior.at(930), close=_prices(s)[0]))


def _reader(expiry=DAY):
    _, _, reader, _ = _inputs()
    reader.auth = "SESSION_PRESENT"
    reader.membership.side_effect = lambda s: _inputs(s.symbol)[2].membership.return_value
    reader.expiries = AsyncMock(return_value=dict(status="success", data=["2026-12-17", "2026-12-24"]))

    async def history(token, first, last):
        rows = []
        for day in trading_days_in_range(first, last):
            p = Session("SENSEX", day)
            for i in range(OPEN, session_spec(day, OPTIONS, index_expiry=expiry).close_min):
                time = datetime.fromtimestamp(p.at(i) / 1000, IST).isoformat()
                rows.append([time, 100, 100.5, 99.5, 100, 200000, 0])
        return dict(status="success", data=dict(instrument_key=token, candles=rows[::-1]))

    reader.history = AsyncMock(side_effect=history)
    return reader


@pytest.mark.parametrize("switch", ["DAILY_PREP", "PREOPEN_STUDY", "OBSERVER", "LOCAL_WS", "MARKET_INPUTS"])
async def test_defaults_off_before_any_reads(enabled, monkeypatch, switch):
    monkeypatch.delenv("ALPHAFORGE_ASTRA_" + switch)
    monkeypatch.setattr(daily_sources, "connection", AsyncMock())
    assert not daily_enabled() and await daily.tick(None, lambda: NOW) is None
    daily_sources.connection.assert_not_awaited()


@pytest.mark.parametrize("day,minute,reason", [
    ("2026-12-25", 535, "NO_REGULAR_SESSION"), ("2026-12-26", 535, "NO_REGULAR_SESSION"),
    ("2099-12-24", 535, "CALENDAR_UNVERIFIED"),
    (DAY, 524, "NOT_STARTED"), (DAY, OPEN, "NOT_STARTED"),
])
async def test_outside_window_does_no_work(database, enabled, monkeypatch, day, minute, reason):
    s = Session("SENSEX", day)
    monkeypatch.setattr(daily_sources, "connection", AsyncMock())
    assert await daily.tick(database, lambda: s.at(minute)) is None
    daily_sources.connection.assert_not_awaited()
    assert await database[market.BOOKS].count_documents({}) == 0
    status = await daily.status(database, s, s.at(minute))
    assert status.get("master", "NOT_STARTED") == reason
    if day == DAY:
        assert status["status"] == ("WAITING" if minute < OPEN else "UNAVAILABLE")


async def test_simultaneous_indices_restart_and_asof(database, monkeypatch, enabled):
    db = database
    for s, previous, expiry in [(N, NIFTY.day, "2026-12-29"), (SENSEX, "2026-12-17", DAY)]:
        await _book(db, s, expiry)
        await _prior(db, s, previous, expiry)
    reader = _reader()
    monkeypatch.setattr(daily_sources, "connection", AsyncMock(return_value=reader.auth))
    monkeypatch.setattr(daily_sources, "Reader", lambda *args: reader)
    checks = await asyncio.gather(*(daily.tick(db, lambda: NOW) for _ in range(2)))
    results = [r for group in checks for r in group if r is not None]
    assert len(results) == 2 and all(c["status"] == "PINNED" for c in results), results
    assert reader.history.await_count == 20
    reader.expiries.assert_not_awaited()
    assert await daily.tick(db, lambda: NOW + 4 * MINUTE) == [None, None]
    assert reader.history.await_count == 20
    for s, count, expiry in ((N, 1, "2026-12-29"), (SENSEX, 4, DAY)):
        assert (await daily.status(db, s, NOW - 1))["status"] == "WAITING"
        before = await live_view.load(db, s, NOW - 1)
        assert not before["readiness"]["preopen_cycle"] and not before["readiness"]["fixed_cash"]
        result = await live_view.load(db, s, NOW)
        ready = result["readiness"]
        assert result["expiry"] == expiry and not result["events"]
        assert ready["preopen_cycle"] and ready["fixed_cash"] and ready["daily_cash"]
        assert not ready["cycle"] and not ready["basket"]
        assert ready["daily"] == dict(master="READY", cycle="PINNED", basket="PINNED", status="PINNED",
                                       upstox=reader.auth, member_count=5, cycle_keys=10,
                                       prior_sessions=count, checked_ms=NOW)
        plan = await market_inputs.plan(db, s, OPEN + 1)
        assert len(plan["tokens"]) == 17
        assert "S5 observer is disabled." in ready["notes"]
        doc = await db.astra_directional_manifest.find_one({"symbol": s.symbol})
        assert doc["cycle"]["previous_source"] == "chain_snapshots"
        assert doc["cycle"]["acquisition"]["provider_days"] == 10 * count
        assert all(k.endswith("|" + expiry) for k in doc["cycle"]["keys"])
        assert len(doc["cycle"]["frozen"]) == count
        assert all(set(v) == {"downloaded_ms", "traded_minutes", "groups"}
                   for day in doc["cycle"]["frozen"].values() for v in day.values())
        row = await db[market.BOOKS].find_one({"_id": daily._key(s)})
        assert len(row["checks"]) == 2 and stamp(row[market.PRUNE_FIELD]) > s.at(930)
    assert not set(await db.list_collection_names()) - {
        market.BOOKS, "chain_snapshots", "candles_1m", "astra_directional_manifest"
    }


async def test_missing_master_auth_then_one_failing_section_retries_only_missing(database, enabled):
    db, s, reader = database, SENSEX, _reader()
    assert (await daily.prepare(db, s, reader, lambda: NOW))["master"] == "MISSING"
    await _book(db, s, DAY)
    await _prior(db, s, "2026-12-17", DAY)
    reader.auth = "AUTH_REQUIRED"
    waiting = await daily.prepare(db, s, reader, lambda: NOW + MINUTE)
    assert waiting["status"] == "WAITING" and waiting["upstox"] == "AUTH_REQUIRED"
    reader.membership.assert_not_awaited()
    reader.auth = "SESSION_PRESENT"
    history = reader.history.side_effect
    reader.history.side_effect = RuntimeError("sensitive provider response")
    partial = await daily.prepare(db, s, reader, lambda: NOW + 2 * MINUTE)
    assert partial["status"] == "PARTIAL" and partial["cycle"] == "HISTORY_READ_UNAVAILABLE"
    assert "sensitive" not in str(await daily.status(db, s, s.at(OPEN)))
    original = await db.astra_directional_manifest.find_one({})
    reader.history.side_effect = history
    resumed = await daily.prepare(db, s, reader, lambda: partial["next_retry_ms"])
    assert resumed["status"] == "PINNED"
    assert reader.actions.await_count == 5
    assert (await db.astra_directional_manifest.find_one({}))["basket"] == original["basket"]


async def test_expired_cache_cannot_assert_missed_open(database, enabled):
    result = await live_view.load(database, SENSEX, SENSEX.at(1100))
    assert result["readiness"]["daily"] == {"status": "UNAVAILABLE"}


async def test_anchor_day_does_not_invent_history_or_drop_variant(database, enabled):
    db, s, reader = database, WED, _reader()
    book = await _book(db, s, "2026-12-29")
    await _prior(db, s, NIFTY.day, book["expiry"])
    check = await daily.prepare(db, s, reader, lambda: s.at(540))
    assert check["prior_sessions"] == 0 and check["status"] == "PINNED"
    reader.history.assert_not_awaited()
    context = await db.astra_directional_manifest.find_one({})
    cut = market.MarketCut(db, s, 615, book, context)
    with pytest.raises(MissingEvidence, match="MISSING_STRICT_CYCLE"):
        await directional_data._history(cut, cut.terms)
    cut.local = {}
    frame = await directional_data._history(cut, cut.terms)
    assert frame["variant"] == preopen_study.CYCLE and frame["history"] == {}
    selected = [t for t in book["terms"] if t["contract_key"] in context["cycle"]["keys"]]
    assert sorted(t["strike"] for t in selected if t["side"] == "CE") == list(range(24950, 25200, 50))
    assert sorted(t["strike"] for t in selected if t["side"] == "PE") == list(range(24850, 25100, 50))


async def test_expiries_fallback_never_guesses_or_substitutes(database, enabled):
    db, s, reader = database, SENSEX, _reader()
    book = await _book(db, s, DAY)
    sessions = trading_days_in_range("2026-12-10", "2026-12-23")
    assert await daily_cycle._previous(db, s, DAY, sessions, reader) == ("2026-12-17", "upstox_expiries")
    reader.expiries.return_value["data"] = ["2026-12-24", "2026-12-31"]
    with pytest.raises(MissingEvidence, match="MISSING_PRIOR_EXPIRY"):
        await daily_cycle.build(db, s, book, reader, lambda: NOW)
    reader.expiries.return_value["data"] = ["2026-12-17"]
    await _prior(db, s, "2026-12-17", DAY)
    await db.option_contracts.insert_one(dict(underlying=s.symbol, expiry_date="2026-12-22"))
    with pytest.raises(MissingEvidence, match="INTERVENING_EXPIRY"):
        await daily_cycle.build(db, s, book, reader, lambda: NOW)
    reader.history.assert_not_awaited()
    book["terms"][8]["expiry"] = "2026-12-31"
    with pytest.raises(MissingEvidence, match="CONTRACT_IDENTITY"):
        daily_cycle._select(s, book, 8200000)


async def test_spot_reference_exact_last_minute_or_block(database, enabled):
    reader = _reader()
    day = "2026-12-23"
    row = ["2026-12-23T15:29:00+05:30", 82000, 82001, 81999, 82000, 0, 0]
    reader.history.side_effect = None
    reader.history.return_value = dict(status="success", data=dict(candles=[row]))
    ref = await daily_cycle._reference(database, SENSEX, day, reader, lambda: NOW)
    reader.history.assert_awaited_once_with(SENSEX.index_key, day, day)
    assert ref["price_paise"] == 8200000
    row[0] = "2026-12-23T15:28:00+05:30"
    with pytest.raises(MissingEvidence, match="MISSING_SPOT_REFERENCE"):
        await daily_cycle._reference(database, SENSEX, day, reader, lambda: NOW)


@pytest.mark.parametrize("arrival", ["existing", "during", "invalid"])
async def test_manual_override_and_rejection_do_not_rewrite_files(database, enabled, monkeypatch, tmp_path, arrival):
    db, s, reader = database, SENSEX, _reader()
    await _book(db, s, DAY)
    await _prior(db, s, "2026-12-17", DAY)
    monkeypatch.setenv(manifest.DIRECTORY, str(tmp_path))
    path = tmp_path / f"{s.symbol}-{s.day}.json"
    manual = dict(source="operator", version="manual-1", published_ms=s.at(520),
                  keys=[f"BSE_EQ|{k}" for k in daily_cash.DEFAULT_ISINS.values()],
                  weights_bps=[800, 600, 500, 400, 300], adjusted=arrival != "invalid")
    contents = json.dumps(dict(schema=manifest.SCHEMA, symbol=s.symbol, session=s.day,
                               expiry=DAY, basket=manual)).encode()
    if arrival == "during":
        def deliver(session):
            path.write_bytes(contents)
            return _inputs(session.symbol)[2].membership.return_value
        reader.membership.side_effect = deliver
    else:
        path.write_bytes(contents)
    check = await daily.prepare(db, s, reader, lambda: NOW)
    doc = await db.astra_directional_manifest.find_one({})
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == contents
    assert check["cycle"] == "PINNED"
    if arrival == "invalid":
        assert check["basket"] == "INVALID_DATED_BASKET" and "basket" not in doc
    else:
        assert doc["basket"]["source"] == "operator" and "variant" not in doc["basket"]
    if arrival != "during":
        reader.actions.assert_not_awaited()


async def test_late_cutoff_and_dead_worker_claim(database, enabled):
    db, s, reader = database, SENSEX, _reader()
    await _book(db, s, DAY)
    await _prior(db, s, "2026-12-17", DAY)
    await db[market.BOOKS].insert_one(dict(_id=daily._key(s), owner="lost", next_ms=NOW + MINUTE))
    assert await daily.prepare(db, s, reader, lambda: NOW) is None
    reader.actions.assert_not_awaited()
    now = NOW + MINUTE

    async def late(*args):
        nonlocal now
        now = daily._end(s)
        return _inputs()[2].actions.return_value
    reader.actions.side_effect = late
    check = await daily.prepare(db, s, reader, lambda: now)
    assert check["basket"] == "PREP_CUTOFF"
    assert await db.astra_directional_manifest.count_documents({}) == 0
    assert (await daily.status(db, s, s.at(OPEN)))["status"] == "MISSED"
    assert await daily.prepare(db, s, reader, lambda: now) is None


@pytest.mark.parametrize("state,expected", [
    ({"connected": False}, "AUTH_REQUIRED"),
    ({"connected": True, "expired": True}, "AUTH_REQUIRED"),
    ({"connected": True, "expired": False, "user_meta": "private"}, "SESSION_PRESENT"),
    (None, "AUTH_UNAVAILABLE"),
])
async def test_auth_is_read_only_and_sanitized(monkeypatch, state, expected):
    monkeypatch.setattr(upstox_client, "get_connection_status", AsyncMock(return_value=state))
    assert await daily_sources.connection() == expected


async def test_reader_get_budget_redaction_and_caches(database, enabled, monkeypatch):
    db, now = database, NOW

    async def sleep(seconds):
        nonlocal now
        now += int(seconds * 1000)
        await asyncio.sleep(0)
    get = AsyncMock(return_value={"status": "success"})
    monkeypatch.setattr(upstox_client, "_base_url", lambda: "https://example.invalid")
    monkeypatch.setattr(upstox_client, "_authenticated_get", get)
    monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (False, False))
    reader = daily_sources.Reader(db, DAY, daily._end(SENSEX), lambda: now, "SESSION_PRESENT", sleep)
    isin = "INE040A01034"
    await asyncio.gather(reader.actions(isin), reader.actions(isin))
    await reader.expiries(N)
    await reader.history("BSE_FO|123", "2026-12-18", "2026-12-23")
    assert get.await_count == 3 and now == NOW + 2 * budget.SPACING_MS
    assert all(c.kwargs == {"retry_429": False} for c in get.await_args_list)
    assert [c.args[0].split(".invalid")[1] for c in get.await_args_list] == [
        "/v2/fundamentals/INE040A01034/corporate-actions",
        "/v2/expired-instruments/expiries?instrument_key=NSE_INDEX%7CNifty%2050",
        "/v3/historical-candle/BSE_FO%7C123/minutes/1/2026-12-23/2026-12-18",
    ]
    get.side_effect = upstox_client.MarketRateLimit("90")
    with pytest.raises(MissingEvidence, match="RATE_LIMITED"):
        await reader.expiries(SENSEX)
    with pytest.raises(MissingEvidence, match="RATE_LIMITED"):
        await reader.expiries(N)
    held = await db[CAPTURES].find_one({"_id": budget.BUDGET})
    assert held["next_ms"] == now + 90_000 and held["limited"] and get.await_count == 4
    now = held["next_ms"]
    get.side_effect = RuntimeError("Upstox token expired or invalid. sensitive")
    with pytest.raises(MissingEvidence, match="^AUTH_REQUIRED$"):
        await reader.expiries(SENSEX)
    assert reader.auth == "AUTH_REQUIRED"
    with pytest.raises(MissingEvidence, match="^AUTH_REQUIRED$"):
        await reader.expiries(N)
    assert get.await_count == 5


async def test_cash_master_cache_duplicate_and_stale(enabled, monkeypatch):
    reader = daily_sources.Reader(None, DAY, daily._end(SENSEX), lambda: NOW, "SESSION_PRESENT")
    header = "instrument_key,exchange,instrument_type,tradingsymbol\n"
    row = "NSE_EQ|INE040A01034,NSE_EQ,EQUITY,HDFCBANK\n"
    now = datetime.fromtimestamp(NOW / 1000, timezone.utc)
    response = SimpleNamespace(headers={"last-modified": format_datetime(now)}, content=gzip.compress((header + row).encode()))
    get = AsyncMock(return_value=response)
    monkeypatch.setattr(market, "_public", get)
    expected = {"INE040A01034": "HDFCBANK"}
    assert await asyncio.gather(reader.equities("NSE"), reader.equities("NSE")) == [expected, expected]
    get.assert_awaited_once_with(market.MASTER.format("NSE"))
    response.headers["last-modified"] = format_datetime(now.replace(day=23))
    with pytest.raises(MissingEvidence, match="STALE_CASH_MASTER"):
        await reader.equities("BSE")
    with pytest.raises(MissingEvidence, match="AMBIGUOUS_CASH_LISTING"):
        daily_sources._equities(gzip.compress((header + row + row).encode()), "NSE")


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("name", ["S2", "S6"])
async def test_daily_preparation_reaches_local_journal_chart_and_replay(database, enabled, monkeypatch, s, side, name):
    db = database
    last, frame = scenario(name, s, s.day, side)[-1]
    cut = _cut(s, last, frame)
    cut.master_ms = s.at(530)
    for t in cut.terms:
        t["strike_paise"] = t["strike"] * 100
    price, step = _prices(s)
    # The existing five-strike signal fixture needs one more strike on each wing for preparation.
    wings = [_term(s, s.day, 111 + i, price + (3 if i < 2 else -3) * step, ("CE", "PE")[i % 2])
             for i in range(4)]
    cut.terms.extend(wings)
    book = await _seed(db, s, cut, cut.spot_bars.return_value, cut.option_bars.return_value)
    previous = "2026-12-15" if s == NIFTY else "2026-12-17"
    await _prior(db, s, previous, s.day)
    names = [f"NSE_EQ|{isin}" for isin in daily_cash.DEFAULT_ISINS.values()]
    mapping = dict(zip(frame.get("basket", {}).get("keys", []), names))
    support = cut.db.candles_1m.rows
    for row in support:
        row.update(volume_mode="minute_delta", instrument=mapping.get(row["instrument"], row["instrument"]))
    await db.candles_1m.insert_many(support)
    check = await daily.prepare(db, s, _reader(s.day), lambda: s.at(540))
    assert check["status"] == "PINNED", check
    if name == "S2":
        chain = cut.chain.return_value
        for ce, pe in (wings[:2], wings[2:]):
            chain["strikes"].append(dict(strike=ce["strike"], ce=dict(instrument_key=ce["instrument_key"], oi=0),
                                         pe=dict(instrument_key=pe["instrument_key"], oi=0)))
        chain["strike_count"] += 2
        await db.chain_snapshots.insert_one(chain)
        tracker = local_ws.Tracker(s, book)
        for m, values in _feed(s, name, side):
            _push(tracker, s, values, s.at(m))
            if m % 5 == 0:
                await local_ws.seal(db, tracker, s.at(m), clock=lambda: s.at(m) + 10)
    scope = observer.identity(s, local=True)
    for minute in range(last - (5 if name == "S6" else 1), last + 1):
        clock = s.at(minute) + observer._wake(minute)
        assert await observer.observe_once(db, s, book, clock=lambda: clock)
        assert not await observer.observe_once(db, s, book, clock=lambda: clock)
        if minute == last - 1:
            before = report(s, await db[SHARED_JOURNAL].find_one({"_id": scope}), clock, local=True)
    strict = await db[SHARED_JOURNAL].find_one({"_id": observer.identity(s)})
    assert not report(s, strict, clock, verify=True)["signals"]
    saved = await db[SHARED_JOURNAL].find_one({"_id": scope})
    view = await live_view.load(db, s, clock)
    monkeypatch.delenv(FLAG)
    monkeypatch.delenv("ALPHAFORGE_ASTRA_PREOPEN_STUDY")
    assert report(s, saved, clock - 1, local=True, verify=True) == before
    result = report(s, saved, clock, local=True, verify=True)
    status = result["strategies"][name]
    assert result["signals"] == [status], status
    (event,) = [e for e in view["events"] if e["kind"] == "signal"]
    assert event["id"] == status["signal_id"] == f"{scope}:{last}:{name}:{side}"
    assert event["contract_key"] == status["contract_key"]
    assert event["variant"] == (preopen_study.DAILY_CASH if name == "S6" else preopen_study.CYCLE)


async def test_missing_future_on_one_index_cannot_interrupt_the_other(database, enabled, monkeypatch):
    db, reader = database, _reader()
    nbook = await _book(db, N, "2026-12-29")
    await db[market.BOOKS].update_one({"_id": nbook["_id"]}, {"$unset": {"future": ""}})
    await _book(db, SENSEX, DAY)
    await _prior(db, SENSEX, "2026-12-17", DAY)
    monkeypatch.setattr(daily_sources, "connection", AsyncMock(return_value=reader.auth))
    monkeypatch.setattr(daily_sources, "Reader", lambda *args: reader)
    a, b = await daily.tick(db, lambda: NOW)
    assert a["master"] == "MISSING_FRONT_FUTURE" and b["status"] == "PINNED"
    assert await db.astra_directional_manifest.count_documents({}) == 1
    assert (await db.astra_directional_manifest.find_one({}))["symbol"] == SENSEX.symbol
    assert await daily.tick(db, lambda: NOW + 1000) == [None, None]
    daily_sources.connection.assert_awaited_once()


async def test_same_index_day_rollover_cannot_reuse_the_previous_preparation(database, enabled):
    db, reader = database, _reader("2026-12-29")
    await _book(db, WED, "2026-12-29")
    await _prior(db, WED, NIFTY.day, "2026-12-29")
    assert (await daily.prepare(db, WED, reader, lambda: WED.at(540)))["status"] == "PINNED"
    assert (await daily.prepare(db, N, reader, lambda: NOW))["master"] == "MISSING"
    await _book(db, N, "2026-12-29")
    await _prior(db, N, WED.day, "2026-12-29")
    # This session shared the current series. It was not an expiry.
    await db.chain_snapshots.update_one({"session_date": WED.day},
        {"$set": {"expiry_date": "2026-12-29", "requested_expiry_date": "2026-12-29"}})
    check = await daily.prepare(db, N, reader, lambda: NOW + MINUTE)
    assert check["status"] == "PINNED" and check["prior_sessions"] == 1
    assert await db.astra_directional_manifest.count_documents({}) == 2
    assert (await daily.status(db, WED, WED.at(OPEN)))["prior_sessions"] == 0


async def test_restart_before_auth_leaves_pinned_sections_unchanged(database, enabled):
    db, reader = database, _reader()
    await _book(db, SENSEX, DAY)
    await _prior(db, SENSEX, "2026-12-17", DAY)
    assert (await daily.prepare(db, SENSEX, reader, lambda: NOW))["status"] == "PINNED"
    original = await db.astra_directional_manifest.find_one({})
    # Simulate a crash between the independent section writes and saving the readiness summary.
    await db[market.BOOKS].update_one({"_id": daily._key(SENSEX)},
        {"$set": {"complete": False, "next_ms": NOW + 2 * MINUTE, "owner": "dead"}})
    reader.auth = "AUTH_REQUIRED"
    partial = await daily.prepare(db, SENSEX, reader, lambda: NOW + 2 * MINUTE)
    assert partial["status"] == "PARTIAL" and partial["upstox"] == "AUTH_REQUIRED"
    assert partial["basket"] == partial["cycle"] == "PINNED"
    reader.auth = "SESSION_PRESENT"
    assert (await daily.prepare(db, SENSEX, reader, lambda: partial["next_retry_ms"]))["status"] == "PINNED"
    assert await db.astra_directional_manifest.find_one({}) == original
    assert reader.history.await_count == 10 and reader.actions.await_count == 5


@pytest.mark.parametrize("active", [False, True])
async def test_worker_is_owned_by_shared_observer_and_dormant_by_default(enabled, monkeypatch, active):
    from app.option_engine import field_clocks, forward_setups, maintenance
    if not active:
        monkeypatch.delenv(FLAG)
    for key in (field_clocks.SOURCE, field_clocks.DIRECTORY):
        monkeypatch.delenv(key, raising=False)
    for module, fn in ((observer, "_watch"), (maintenance, "maintain"), (market_inputs, "run"),
                       (market_inputs, "run_fields"), (forward_setups, "run"), (daily, "run")):
        monkeypatch.setattr(module, fn, AsyncMock())
    await observer.run(None)
    assert daily.run.await_count == int(active)
    forward_setups.run.assert_awaited_once_with(None)
    assert observer._watch.await_count == 2 and market_inputs.run.await_count == 1
