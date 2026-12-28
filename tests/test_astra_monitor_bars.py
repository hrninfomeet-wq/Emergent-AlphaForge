"""Offline monitor snippets. Only the seeded disposable database is touched."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.option_engine import monitor_bars as monitor
from app.option_engine.config import MINUTE, OPEN, Session
from app.option_engine.market import BOOKS
from app.option_engine.market_inputs import SOURCE, WS_SOURCE, _key, _ws_key
from tests.test_astra_shared_observer import database

NIFTY = Session("NIFTY", "2026-12-22")
SENSEX = Session("SENSEX", "2026-12-24")


def stream(monkeypatch, key, now, **change):
    tick = dict(instrument_key=key, source="upstox_ws_v3", initial_snapshot=False,
                stream_connection="foo", stream_connected_ms=now-100_000,
                ts=now-200, received_ts=now-100, ingest_ts=now-50, last_price=102)
    tick.update(change)
    feed = SimpleNamespace(status=lambda: dict(connected=True, instrument_keys=[key]),
                           latest_tick_for=lambda requested: tick)
    monkeypatch.setattr(monitor, "_feed", lambda: feed)
    return tick


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["BSE_FO|123", "NSE_FO|bad", "NSE_INDEX|Nifty Bank",
                                  "NSE_FO|3.foo", "NSE_FO|2|2026-12-22", "", None])
async def test_bad_instrument_never_queries_database(key):
    with pytest.raises(ValueError):
        await monitor.load(None, NIFTY, key, NIFTY.at(600))


@pytest.mark.asyncio
async def test_clock_boundaries():
    s = NIFTY
    with pytest.raises(ValueError):
        await monitor.load(None, s, s.index_key, s.at(1440))
    for ts in (s.at(OPEN)-1, s.at(930)):
        assert not (await monitor.load(None, s, s.index_key, ts))["bars"]
    holiday = Session("NIFTY", "2026-12-25")
    assert not (await monitor.load(None, holiday, holiday.index_key, holiday.at(615)))["bars"]


@pytest.mark.asyncio
@pytest.mark.parametrize("connected, subscribed", [(False, True), (True, False)])
async def test_no_subscriptions_or_reads_of_inactive_quotes(monkeypatch, connected, subscribed):
    key = NIFTY.index_key
    status = dict(connected=connected, instrument_keys=[key] if subscribed else [])
    monkeypatch.setattr(monitor, "_feed", lambda: SimpleNamespace(status=lambda: status))
    result = await monitor.load(None, NIFTY, key, NIFTY.at(OPEN)+100)
    assert not result["bars"]


@pytest.mark.asyncio
async def test_only_completed_in_scope_socket_receipts(database, monkeypatch):
    s = SENSEX
    end = s.at(OPEN+1)
    now = end+3000
    stream(monkeypatch, s.index_key, now, ts=end-1)
    receipt = dict(
        _id=_ws_key(s, OPEN+1), symbol=s.symbol, session=s.day, master_ms=s.at(530),
        expiry=s.day, source=WS_SOURCE, minute=OPEN+1, sealed_ms=end+2500,
        bars={s.index_key: dict(key=s.index_key, final=True, source=WS_SOURCE, end_ms=end,
                                frame_ms=end+100, received_ms=end+200,
                                open=1200, high=1500, low=1000, close=1300)})
    await database[BOOKS].insert_one(receipt)
    result = await monitor.load(database, s, s.index_key, now)
    assert result["bars"] == [dict(time=s.at(OPEN)//1000, open=12, high=15, low=10, close=13)]
    assert not (await monitor.load(database, s, s.index_key, end+2400))["bars"]


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_index_scope_revisions_and_live_gate(database, monkeypatch, s):
    end = s.at(650)
    now = end+5500
    tick = stream(monkeypatch, s.index_key, now)
    await database.ticks.insert_many([
        dict(tick, ts=end+200, received_ts=end+220, ingest_ts=end+245, last_price=99),
        dict(tick, ts=end+400, received_ts=end+440, ingest_ts=end+450, last_price=97),
        dict(tick, ts=end+800, received_ts=end+840, ingest_ts=end+850, last_price=81, stream_connection="old"),
    ])
    previous = dict(bar_status="final", available_ms=end+50, open=94, high=98, low=90, close=96)
    await database.candles_1m.insert_many([
        dict(previous, instrument=s.symbol, ts=end-MINUTE, bar_history=[previous],
             available_ms=now+100, close=95),
        dict(previous, instrument=s.symbol, ts=end-61*MINUTE),
        dict(previous, instrument=s.symbol, ts=end),
        dict(previous, instrument=s.symbol, ts=end-2*MINUTE, low=99),
    ])
    r = await monitor.load(database, s, s.index_key, now)
    assert r == dict(instrument_key=s.index_key, timeframe="1m", as_of_ms=now, bars=[
        dict(time=(end-MINUTE)//1000, open=94, high=98, low=90, close=96),
        dict(time=end//1000, open=99, high=102, low=97, close=102)])
    for change in [dict(ts=end-1), dict(ingest_ts=now+1), dict(initial_snapshot=True),
                   dict(instrument_key="other"), dict(received_ts=now+1), dict(stream_connection=None)]:
        original = tick.copy()
        tick.update(change)
        assert (await monitor.load(database, s, s.index_key, now))["bars"] == r["bars"][:1]
        tick.update(original)


@pytest.mark.asyncio
async def test_history_uses_dated_partial_index_without_scanning_other_contracts(database):
    table = database.options_1m
    await table.create_index(
        [("contract_key", 1), ("ts", 1)], unique=True, name="options_contract_key_ts_unique",
        partialFilterExpression={"contract_key": {"$exists": True, "$type": "string"}},
    )
    start, end = NIFTY.at(600), NIFTY.at(602)
    key = "NSE_FO|123|2026-12-22"
    await table.insert_many([
        *({"ts": start, "instrument_key": f"NSE_FO|{i}"} for i in range(200)),
        {"ts": start, "contract_key": "NSE_FO|123|2026-12-29"},
        *({"ts": NIFTY.at(i), "contract_key": key} for i in (602, 601, 600, 599)),
    ])
    cursor = monitor._history_cursor(database, NIFTY, {"contract_key": key}, start, end)
    stats = (await cursor.explain())["executionStats"]
    assert stats["totalKeysExamined"] == stats["totalDocsExamined"] == 2
    rows = await cursor.to_list(length=monitor.LIMIT)
    assert [(r["contract_key"], r["ts"]) for r in rows] == [(key, start), (key, start + MINUTE)]


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_option_frozen_master_history_cache_and_real_ticks(database, monkeypatch, s):
    key = s.study.segment+"|123"
    contract = key+"|"+s.day
    end, known = s.at(600), s.at(530)
    now = end+2000
    tick = stream(monkeypatch, key, now)
    assert not (await monitor.load(database, s, key, now))["bars"]
    await database[BOOKS].insert_one(dict(
        _id=f"market-v1:{s.symbol}:{s.day}", symbol=s.symbol, session=s.day, known_ms=known,
        expiry=s.day, terms=[dict(symbol=s.symbol, expiry=s.day, strike=23000, side="CE",
                                  tick_paise=5, instrument_key=key, contract_key=contract)]))
    with pytest.raises(ValueError):
        await monitor.load(database, s, key+"4", now)
    await database[BOOKS].insert_one(dict(
        _id=_key(s, 600), symbol=s.symbol, session=s.day, master_ms=known, expiry=s.day, source=SOURCE,
        minute=600, requested_ms=end, received_ms=end+20,
        bars={contract: dict(key=contract, final=True, end_ms=end, received_ms=end+20,
                             open=9900, high=11000, low=9800, close=10100, volume=10)}))
    row = dict(instrument_key=key, underlying=s.symbol, contract_key=contract, expiry_date=s.day,
               side="CE", strike=23000, volume=15, open=94, high=100, low=90, close=99,
               last_retrieved_at=datetime.fromtimestamp(end/1000, timezone.utc))
    await database.options_1m.insert_many([
        dict(row, ts=end-2*MINUTE, bar_end_ts=end-MINUTE),
        dict(row, ts=end-3*MINUTE, bar_end_ts=end-2*MINUTE, side="PE")])
    await database.ticks.insert_many([
        dict(tick, ts=end+50, last_price=98), dict(tick, ts=end+80, last_price=107),
        dict(tick, ts=end+100, stream_connection="old", last_price=130)])
    r = await monitor.load(database, s, key, now)
    assert (r["expiry"], r["strike"], r["side"]) == (s.day, 23000, "CE")
    assert r["bars"] == [
        dict(time=(end-2*MINUTE)//1000, open=94, high=100, low=90, close=99),
        dict(time=(end-MINUTE)//1000, open=99, high=110, low=98, close=101),
        dict(time=end//1000, open=98, high=107, low=98, close=102)]
    tick["side"] = "PE"
    assert (await monitor.load(database, s, key, now))["bars"] == r["bars"][:2]


class _Tape:
    """Local tick query stub for monitor timing checks without a configured database."""
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, projection):
        self.matches = [r for r in self.rows
                        if r["instrument_key"] == query["instrument_key"]
                        and r["stream_connection"] == query["stream_connection"]
                        and query["ts"]["$gte"] <= r["ts"] <= query["ts"]["$lte"]
                        and r["ingest_ts"] <= query["ingest_ts"]["$lte"]]
        return self

    def sort(self, key, order):
        self.matches.sort(key=lambda row: row[key], reverse=order < 0)
        return self

    def limit(self, n):
        self.matches = self.matches[:n]
        return self

    def max_time_ms(self, _):
        return self

    async def to_list(self, length):
        return self.matches[:length]


@pytest.mark.asyncio
@pytest.mark.parametrize("minute, offset, latest, prior", [
    (630, 40804, (40920, 40226, 40323), (39729, 40131, 40236)),
    (631, 40799, (40980, 40629, 40731), (39122, 39526, 39629)),
])
async def test_monitor_bse_leading_print_waits_for_its_own_clock(monkeypatch, minute, offset, latest, prior):
    # Recorded trade, provider and ingestion clocks relative to minute start. Synthetic prices.
    s = Session("SENSEX", "2026-12-28")
    key = "BSE_FO|821721"
    term = dict(tick_paise=5, expiry="2026-12-31", side="CE", strike=82300, contract_key=key+"|2026-12-31")
    start = s.at(minute)
    now = start + offset
    tick = stream(monkeypatch, key, now, ts=start+latest[0], received_ts=start+latest[1],
                  ingest_ts=start+latest[2], last_price=900)
    previous = dict(tick, ts=start+prior[0], received_ts=start+prior[1], ingest_ts=start+prior[2], last_price=104)
    earlier = dict(tick, ts=start+100, received_ts=start+200, ingest_ts=start+300, last_price=98)
    db = SimpleNamespace(ticks=_Tape([tick, previous, earlier]))
    assert not monitor._trade(tick, key, term, start, now, "foo")
    assert await monitor._forming(db, s, key, term, start, now) == dict(
        time=start//1000, open=98, high=104, low=98, close=104)
    assert await monitor._forming(db, s, key, term, start, tick["ts"]) == dict(
        time=start//1000, open=98, high=900, low=98, close=900)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [
    "no_tape", "future_only", "new_connection", "stale", "wrong_leg", "other_minute",
    "ingested_later", "over_cap", "bad_head", "excess_lead", "nse", "next_minute",
])
async def test_monitor_ahead_fallback_fails_closed(monkeypatch, case):
    s = NIFTY if case == "nse" else SENSEX
    key = s.study.segment+"|123"
    term = dict(tick_paise=5, expiry=s.day, side="CE", strike=23000, contract_key=key+"|"+s.day)
    start = s.at(630)
    now = start + (59950 if case == "next_minute" else 10000)
    tick = stream(monkeypatch, key, now, ts=now+100)
    prior = dict(tick, ts=now-1000, received_ts=now-900, ingest_ts=now-800, last_price=104)
    rows = {
        "no_tape": [],
        "future_only": [tick],
        "new_connection": [dict(prior, stream_connection="old")],
        "stale": [dict(prior, ts=now-monitor.SILENCE_MS-1)],
        "wrong_leg": [dict(prior, side="PE")],
        "other_minute": [dict(prior, ts=start-1)],
        "ingested_later": [dict(prior, ingest_ts=now+1)],
    }.get(case, [prior])
    if case == "over_cap":
        rows = [dict(prior, ts=prior["ts"]-i) for i in range(513)]
    elif case == "bad_head":
        tick["initial_snapshot"] = True
    elif case == "excess_lead":
        tick["ts"] = tick["received_ts"] + monitor.BSE_LEAD_MS + 1
    db = SimpleNamespace(ticks=_Tape(rows))
    assert await monitor._forming(db, s, key, term, start, now) is None
