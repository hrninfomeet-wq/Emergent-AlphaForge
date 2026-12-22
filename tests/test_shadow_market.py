import asyncio
import gzip
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import shadow_market as m


DAY = "2026-11-20"
OPEN = int(datetime.fromisoformat(DAY + "T09:15:00+05:30").timestamp() * 1000)
AT = OPEN + 45 * m.MINUTE


class Collection:
    def __init__(self):
        self.rows = {}

    async def find_one(self, query):
        return self.rows.get(query["_id"])

    async def update_one(self, query, update, **_):
        self.rows.setdefault(query["_id"], update["$setOnInsert"])


def db():
    return SimpleNamespace(shadow_constituent_closes=Collection(), shadow_index_membership=Collection())


def members(symbol):
    return m._member_keys(symbol, [f"INE{i:09d}" for i in range(m.SIZES[symbol])])


def sensex():
    official = {"Table": [dict(index_Code=16, TransDate="2026-10-30T00:00:00", SCRIP_CODE=str(i))
                          for i in range(30)]}
    holdings = [{"header": dict(bseScriptCode=str(i), isin=f"INE{i:09d}")} for i in range(30)]
    props = dict(isBse=True, indexData=dict(header=dict(searchId="sp-bse-sensex"), childAssets=holdings))
    return official, '<script id="__NEXT_DATA__">' + json.dumps({"props": {"pageProps": props}}) + "</script>"


def bar(key, stamp, close=100.0, volume=30):
    return dict(instrument_token=key, prev_ohlc=dict(ts=stamp, open=100, low=90, high=125,
                                                    close=close, volume=volume))


def contracts(expiry="2026-11-23", symbol="NIFTY"):
    venue = m.VENUES[symbol] + "_FO"
    header = "exchange,instrument_type,name,expiry,instrument_key,exchange_token,option_type,strike,tick_size,lot_size"
    lines = [header]
    for i, (strike, side) in enumerate(((100, "CE"), (100, "PE"), (110, "CE"), (110, "PE"))):
        lines.append(f"{venue},OPTIDX,{symbol},{expiry},{venue}|{i},{i},{side},{strike},0.05,20")
    return m._contracts(gzip.compress("\n".join(lines).encode()), symbol, DAY)


def full_quote(key, now):
    return dict(data={"display": dict(instrument_token=key, timestamp=m._local(now).isoformat(),
                                     last_trade_time=str(now - 200),
                                     depth=dict(buy=[dict(price=100, quantity=20)],
                                                sell=[dict(price=101, quantity=40)]))})


def test_provider_memberships_require_count_identity_and_dated_agreement():
    official, page = sensex()
    keys, reference = m._sensex_members(official, page, DAY)
    assert keys == members("SENSEX") and reference == "2026-10-30"
    official["Table"][0]["SCRIP_CODE"] = "bad"
    with pytest.raises(ValueError):
        m._sensex_members(official, page, DAY)
    official, page = sensex()
    with pytest.raises(ValueError):
        m._sensex_members(official, page, "2027-01-20")
    for broken in ([members("NIFTY")[0]] * 50, ["INE000000000"] * 49):
        with pytest.raises(ValueError):
            m._member_keys("NIFTY", broken)


def test_ohlc_requires_exact_venue_traded_aligned_minute_and_unique_identity():
    keys = {"A", "B", "C", "D", "F"}
    rows = [bar("A", AT), bar("A", AT, 101), bar("B", AT - m.MINUTE), bar("C", AT, volume=0),
            bar("D", AT), bar("E", AT), bar("F", AT, close=130)]
    assert list(m._closed_bars({"data": dict(enumerate(rows))}, keys, AT)) == ["D"]


@pytest.mark.asyncio
async def test_forward_recorder_batches_both_baskets_and_replay_requires_pair(monkeypatch):
    market_db = db()
    now = [AT + 3_000]
    market = m.ShadowMarket(market_db, clock=lambda: now[0])
    async def membership(symbol, day):
        return dict(keys=members(symbol), sources=["official"])
    async def candles(path, keys):
        assert path.endswith("/ohlc") and len(keys) == 80
        stamp = now[0] // m.BUCKET * m.BUCKET - m.MINUTE
        return {"data": {k: bar(k, stamp, 102 if now[0] > AT + m.BUCKET else 100) for k in keys}}
    monkeypatch.setattr(m, "_membership", AsyncMock(side_effect=membership))
    provider = AsyncMock(side_effect=candles)
    monkeypatch.setattr(m, "_broker", provider)
    await asyncio.gather(market.record(now[0]), market.record(now[0]))
    assert provider.await_count == 1
    assert (await market.breadth("NIFTY", DAY, AT))["up"] is None
    now[0] += m.BUCKET
    await market.record(now[0])
    await market.record(now[0])
    assert provider.await_count == 2 and len(market_db.shadow_constituent_closes.rows) == 4
    restarted = m.ShadowMarket(market_db, clock=lambda: now[0])
    for symbol in m.VENUES:
        result = await restarted.breadth(symbol, DAY, AT + m.BUCKET)
        assert (result["coverage"], result["up"], result["down"], result["observed_ms"]) == (1, 1, 0, now[0])
    row = market_db.shadow_constituent_closes.rows[f"{DAY}:NIFTY:{AT}"]
    for k in members("NIFTY")[:3]:
        row["bars"].pop(k)
    partial = await restarted.breadth("NIFTY", DAY, AT + m.BUCKET)
    assert (partial["coverage"], partial["up"], partial["reason"]) == (.94, None, "insufficient_constituent_coverage")
    assert (await restarted.breadth("SENSEX", DAY, AT + m.BUCKET + 1))["coverage"] == 0
    now[0] -= 2 * m.BUCKET
    assert (await restarted.breadth("SENSEX", DAY, AT + m.BUCKET))["coverage"] == 0


def test_signal_time_atm_uses_full_dated_chain_and_rolls_on_expiry_day():
    for symbol in m.VENUES:
        book = contracts(symbol=symbol)
        row, err = m._select(book, "PE", 106, DAY)
        assert not err and (row["strike"], row["side"], row["tick_size"], row["lot_size"]) == (110, "PE", .05, 20)
        assert m._select(book, "CE", 105, DAY)[0]["strike"] == 100
        assert m._select(book, "CE", 125, DAY)[1] == "atm_strike_missing"
        book.pop(row["instrument_key"])
        assert m._select(book, "PE", 106, DAY)[0] is None
        expiring = contracts(DAY, symbol)
        assert m._select(expiring, "CE", 100, DAY)[1] == "next_listed_expiry_unavailable"
        next_book = contracts(symbol=symbol)
        for idx, next_contract in enumerate(next_book.values(), 10):
            key = f"{m.VENUES[symbol]}_FO|{idx}"
            expiring[key] = dict(next_contract, instrument_key=key)
        for side in ("CE", "PE"):
            chosen, error = m._select(expiring, side, 106, DAY)
            assert not error and chosen["expiry_rollover"] and chosen["front_expiry"] == DAY
            assert (chosen["expiry"], chosen["side"], chosen["strike"]) == ("2026-11-23", side, 110)


@pytest.mark.asyncio
@pytest.mark.parametrize("side", ["CE", "PE"])
async def test_requested_sensex_paper_expiry_requires_the_exact_same_day_contract(monkeypatch, side):
    from app.mtf_resumption import SETUPS, target_expiry
    from app.shadow_journal import make_plan
    day, symbol = "2026-12-03", "SENSEX"
    now = int(datetime.fromisoformat(day + "T10:05:02+05:30").timestamp() * 1000)
    previous = now // m.MINUTE * m.MINUTE - m.MINUTE
    book = contracts(day, symbol)
    for idx, row in enumerate(contracts("2026-12-10", symbol).values(), 10):
        key = f"BSE_FO|{idx}"
        book[key] = dict(row, instrument_key=key)
    market = m.ShadowMarket(db(), clock=lambda: now)
    monkeypatch.setattr(market, "_master", AsyncMock(return_value=book))
    priced = []
    async def fetch(path, keys):
        key, = keys
        priced.append(key)
        return dict(data={"quote": bar(key, previous)}) if path.endswith("/ohlc") else full_quote(key, now)
    monkeypatch.setattr(m, "_broker", fetch)
    for setup in SETUPS:
        candidate = {"side": side, "setup": setup, "kind": "experiment", "research_only": True}
        expiry = target_expiry(symbol, day, candidate)
        assert expiry == day
        assert target_expiry("NIFTY", day, candidate) is None
        assert target_expiry(symbol, "2026-12-10", candidate) is None
        quote = await market.option(symbol, side, 106, now, target_expiry=expiry)
        plan, error = make_plan(candidate, quote, now, day, symbol)
        assert not error and plan["dte"] == 0 and not plan["contract"]["expiry_rollover"]
        assert plan["contract"]["expiry"] == day and set(priced) == {plan["contract"]["instrument_key"]}
        assert make_plan({"side": side}, quote, now, day, symbol)[1]
        assert make_plan(candidate, dict(quote, expiry="2026-12-10"), now, day, symbol)[1]
    future = {key: row for key, row in book.items() if row["expiry"] > day}
    assert m._select(future, side, 106, day, target_expiry=day) == (None, "requested_expiry_unavailable")


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol,day,next_expiry,side", [
    ("NIFTY", "2026-11-23", "2026-12-01", "CE"),
    ("SENSEX", "2026-11-26", "2026-12-03", "PE"),
])
async def test_expiry_rollover_prices_only_the_selected_future_contract(monkeypatch, symbol, day, next_expiry, side):
    from app.shadow_journal import make_plan
    now = int(datetime.fromisoformat(day + "T10:05:02+05:30").timestamp() * 1000)
    previous = now // m.MINUTE * m.MINUTE - m.MINUTE
    book = contracts(day, symbol)
    for idx, contract in enumerate(contracts(next_expiry, symbol).values(), 10):
        key = f"{m.VENUES[symbol]}_FO|{idx}"
        book[key] = dict(contract, instrument_key=key)
    market = m.ShadowMarket(db(), clock=lambda: now)
    monkeypatch.setattr(market, "_master", AsyncMock(return_value=book))
    keys_priced = []
    async def fetch(path, keys):
        key, = keys
        keys_priced.append(key)
        return dict(data={"quote": bar(key, previous)}) if path.endswith("/ohlc") else full_quote(key, now)
    monkeypatch.setattr(m, "_broker", fetch)
    quote = await market.option(symbol, side, 106, now)
    plan, error = make_plan({"side": side}, quote, now, day, symbol)
    assert error is None and plan["contract"]["expiry_rollover"] is True
    assert plan["contract"]["expiry"] == next_expiry and plan["contract"]["front_expiry"] == day
    assert len(keys_priced) == 2 and set(keys_priced) == {plan["contract"]["instrument_key"]}
    assert plan["dte"] > 0 and plan["stop"] < plan["entry_limit"] < plan["target"]


@pytest.mark.asyncio
async def test_exact_atm_previous_low_and_quotes_share_held_book(monkeypatch):
    now = AT + 2_000
    market = m.ShadowMarket(db(), clock=lambda: now)
    book = contracts()
    monkeypatch.setattr(market, "_master", AsyncMock(return_value=book))
    async def fetch(path, keys):
        key, = keys
        if path.endswith("/ohlc"):
            return dict(data={"display": bar(key, AT - m.MINUTE)})
        return full_quote(key, now)
    mock = AsyncMock(side_effect=fetch)
    monkeypatch.setattr(m, "_broker", mock)
    q = await market.option("NIFTY", "PE", 106, now)
    assert (q["instrument_key"], q["side"], q["strike"], q["previous_low"], q["previous_bar_ms"]) == (
        "NSE_FO|3", "PE", 110, 90, AT - m.MINUTE)
    assert q["previous_bar_source"] == "upstox_ohlc" and "previous_bar_fallback" not in q
    q2 = await market.quote(q["instrument_key"], now)
    assert (q2["bid_qty"], q2["ask_qty"], q2["quote_ms"], q2["received_ms"]) == (20,40,now - 200,now)
    assert mock.await_count == 2
    mock.side_effect = lambda p, keys: dict(data={"bad": bar(keys[0], AT)})
    monkeypatch.setattr(m, "_market_get", AsyncMock(return_value={"data": {"candles": []}}))
    assert (await market.option("NIFTY","PE",106,now))["reason"] == "previous_closed_option_bar_missing"


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["exact", "no_trade", "missing", "duplicate", "late"])
async def test_option_recovers_only_the_exact_traded_candle_before_quote_expires(monkeypatch, case):
    now = [AT + 2_000]
    expected = AT - m.MINUTE
    market = m.ShadowMarket(db(), clock=lambda: now[0])
    monkeypatch.setattr(market, "_master", AsyncMock(return_value=contracts(symbol="SENSEX")))

    async def fetch(path, keys):
        key, = keys
        if path.endswith("/ohlc"):
            stale = bar(key, expected - m.MINUTE)
            stale["live_ohlc"] = bar(key, expected)["prev_ohlc"]
            return {"data": {"stale": stale}}
        return full_quote(key, now[0])

    async def intraday(path):
        assert path == "/v3/historical-candle/intraday/BSE_FO%7C3/minutes/1"
        exact = [m._local(expected).isoformat(), 100, 103, 98, 102, 0 if case == "no_trade" else 20]
        rows = [[m._local(t).isoformat(), 100, 103, 96, 102, 40] for t in (AT, expected - m.MINUTE)]
        if case != "missing":
            rows.insert(1, exact)
        if case == "duplicate":
            rows.append(exact)
        if case == "late":
            now[0] += m.QUOTE_MAX_AGE - 199  # one ms beyond the trade-age limit
        return {"data": {"candles": rows}}

    monkeypatch.setattr(m, "_broker", fetch)
    fallback = AsyncMock(side_effect=intraday)
    monkeypatch.setattr(m, "_market_get", fallback)
    result = await market.option("SENSEX", "PE", 106, now[0])
    fallback.assert_awaited_once()
    assert result["previous_bar_fallback"] is True and result["previous_bar_ms"] == expected
    if case == "exact":
        assert "reason" not in result
        assert result["instrument_key"] == "BSE_FO|3"
        assert result["previous_low"] == 98 and result["previous_bar_source"] == "upstox_intraday"
    else:
        assert result["reason"] == ("decision_inputs_arrived_late" if case == "late"
                                    else "previous_closed_option_bar_missing")
        assert "previous_low" not in result


def test_quote_rejects_fresh_reply_for_old_trade_wrong_token_and_crossed_book():
    c = list(contracts().values())[0]
    key = c["instrument_key"]
    payload = full_quote(key, AT)
    row = payload["data"]["display"]
    row["last_trade_time"] = str(AT-10_000)
    assert m._book_quote(row, c, AT)["reason"] == "stale_option_quote"
    row["last_trade_time"] = str(AT-10)
    row["depth"]["sell"][0]["price"] = 95
    assert m._book_quote(row, c, AT)["reason"] == "invalid_option_book"
    row["instrument_token"] = "NSE_FO|8888"
    assert m._book_quote(row, c, AT)["reason"] == "exact_quote_missing"


@pytest.mark.asyncio
async def test_existing_stream_uses_frame_and_receipt_and_respects_rest_budget(monkeypatch):
    now = AT + 2_000
    book = contracts()
    c = list(book.values())[0]
    tick = dict(instrument_key=c["instrument_key"], received_ts=now - 200, ingest_ts=now - 80,
                best_bid_quantity=20, best_ask_quantity=40, best_bid_price=100, best_ask_price=101)
    market = m.ShadowMarket(db(), clock=lambda:now, tick_lookup=lambda _:tick)
    monkeypatch.setattr(market, "_master", AsyncMock(return_value=book))
    rest = AsyncMock()
    monkeypatch.setattr(m, "_broker", rest)
    q = await market.quote(c["instrument_key"], now)
    assert q["quote_source"] == "upstox_stream" and q["received_ms"] == tick["ingest_ts"]
    tick["ingest_ts"] -= m.MINUTE
    market._rest_times.extend([now] * 40)
    assert (await market.quote(c["instrument_key"], now))["reason"] == "shadow_quote_budget_reached"
    assert rest.await_count == 0


@pytest.mark.asyncio
async def test_master_must_have_today_publication_timestamp(monkeypatch):
    now = AT + 2_000
    market = m.ShadowMarket(db(), clock=lambda: now)
    previous_day = SimpleNamespace(headers={"last-modified": "Wed, 18 Nov 2026 23:57:47 GMT"})
    fetch = AsyncMock(return_value=previous_day)
    monkeypatch.setattr(m, "_public", fetch)
    assert await market._master("NIFTY", DAY) == {}
    assert await market._master("NIFTY", DAY) == {}
    assert fetch.await_count == 1


@pytest.mark.asyncio
async def test_empty_and_stale_capture_is_reported_as_partial_without_backfill(monkeypatch):
    now = [AT + 43_000]
    market = m.ShadowMarket(db(), clock=lambda: now[0])
    monkeypatch.setattr(m, "_membership", AsyncMock(side_effect=lambda s,d:dict(keys=members(s),sources=["current"])))
    feed = AsyncMock(return_value={"data": {"previous": bar(members("NIFTY")[0], AT - 2 * m.MINUTE)}})
    monkeypatch.setattr(m, "_broker", feed)
    await market.record(now[0])
    assert all(not r["bars"] for r in market.db.shadow_constituent_closes.rows.values())
    now[0] += m.BUCKET
    await market.record(now[0])
    result = await market.breadth("NIFTY", DAY, AT + m.BUCKET)
    assert result["coverage"] == 0 and result["up"] is None


@pytest.mark.asyncio
async def test_cold_session_open_and_close_boundaries(monkeypatch):
    now = [OPEN - 1000]
    market = m.ShadowMarket(db(), clock=lambda: now[0])
    get_members = AsyncMock(side_effect=lambda s,d: dict(keys=members(s), sources=["current"]))
    monkeypatch.setattr(m, "_membership", get_members)
    monkeypatch.setattr(market, "_master", AsyncMock(return_value=contracts()))
    async def batch(path, keys):
        expected = now[0] // m.BUCKET * m.BUCKET - m.MINUTE
        return {"data": {k: bar(k, expected) for k in keys}}
    quote = AsyncMock(side_effect=batch)
    monkeypatch.setattr(m, "_broker", quote)
    await market.record(now[0])
    assert not get_members.await_count and not quote.await_count
    now[0] = OPEN + 2000
    await market.record(now[0])
    assert get_members.await_count == 2 and quote.await_count == 0
    assert (await market.option("NIFTY", "CE", 100, now[0]))["reason"] == "previous_closed_option_bar_missing"
    for sequence in (1, 2):
        now[0] = OPEN + sequence * m.BUCKET + 2000
        await market.record(now[0])
        b = await market.breadth("SENSEX", DAY, OPEN + sequence * m.BUCKET)
        assert b["coverage"] == (0 if sequence == 1 else 1)
    final = int(datetime.fromisoformat(DAY + "T15:15:00+05:30").timestamp() * 1000)
    now[0] = final + 2000
    await market.record(now[0])
    assert len(market.db.shadow_constituent_closes.rows) == 6
    now[0] += m.BUCKET
    await market.record(now[0])
    assert len(market.db.shadow_constituent_closes.rows) == 6
    now[0] = int(datetime.fromisoformat(DAY + "T15:40:00+05:30").timestamp() * 1000)
    assert (await market.quote("NSE_FO|0", now[0]))["reason"] == "invalid_quote_session_or_key"


@pytest.mark.asyncio
async def test_previous_low_cannot_cross_signal_minute_on_slow_provider(monkeypatch):
    now = [AT + m.MINUTE - 100]
    market = m.ShadowMarket(db(), clock=lambda: now[0])
    book = contracts()
    monkeypatch.setattr(market, "_master", AsyncMock(return_value=book))
    monkeypatch.setattr(market, "_quote", AsyncMock(return_value=dict(quote_ms=now[0]-100)))
    async def delayed(path, keys):
        now[0] += 200
        return {"data": {"k": bar(keys[0], AT - m.MINUTE)}}
    monkeypatch.setattr(m, "_broker", delayed)
    assert (await market.option("NIFTY","CE",100,now[0]))["reason"] == "decision_inputs_arrived_late"
    assert (await market.quote("NSE_FO|0", now[0] + 1))["reason"] == "invalid_quote_session_or_key"


@pytest.mark.asyncio
async def test_mixed_venue_poll_shares_one_depth_request_and_cache_with_single_quote(monkeypatch):
    now = AT + 3_000
    stream_key, cache_key = "NSE_FO|0", "BSE_FO|0"
    tick = dict(instrument_key=stream_key, received_ts=now-120, ingest_ts=now-60,
                best_bid_quantity=20, best_ask_quantity=20, best_bid_price=31, best_ask_price=32)
    market = m.ShadowMarket(db(), clock=lambda:now, tick_lookup=lambda k:tick if k == stream_key else None)
    market._roll(DAY)
    books = {s: contracts(symbol=s) for s in m.VENUES}
    monkeypatch.setattr(market, "_master", AsyncMock(side_effect=lambda s,day:books[s]))
    cached = m._book_quote(full_quote(cache_key,now-1_000)["data"]["display"], books["SENSEX"][cache_key], now-1_000)
    market._quotes[cache_key] = now-1_000, cached

    def broker(path, keys):
        assert path == "/v2/market-quote/quotes"
        assert set(keys) == {"NSE_FO|1","BSE_FO|1","BSE_FO|2","NSE_FO|2","NSE_FO|3"}
        rows = {k:full_quote(k, now)["data"]["display"] for k in keys if k != "NSE_FO|2"}
        rows["BSE_FO|2"]["depth"]["sell"] = []
        rows["duplicate-token"] = dict(rows["NSE_FO|3"])
        rows["foreign-token"] = full_quote("BSE_FO|9999",now)["data"]["display"]
        return {"data":rows}

    fetch = AsyncMock(side_effect=broker)
    monkeypatch.setattr(m, "_broker", fetch)
    keys = [stream_key,cache_key,"NSE_FO|1","BSE_FO|1","BSE_FO|2","NSE_FO|2","NSE_FO|3","NSE_FO|1",
            "NSE_FO|9999","UNKNOWN"]
    snapshots = await market.quotes(keys, now)
    assert set(snapshots) == set(keys)
    assert snapshots[stream_key]["quote_source"] == "upstox_stream" and snapshots[cache_key] == cached
    assert all(snapshots[k]["instrument_key"] == k for k in ("NSE_FO|1","BSE_FO|1"))
    assert snapshots["NSE_FO|2"]["reason"] == snapshots["NSE_FO|3"]["reason"] == "exact_quote_missing"
    assert snapshots["BSE_FO|2"]["reason"] == "invalid_option_book"
    assert snapshots["NSE_FO|9999"]["reason"] == "exact_contract_unavailable"
    assert snapshots["UNKNOWN"]["reason"] == "invalid_quote_session_or_key"
    assert len(market._rest_times) == 1 and fetch.await_count == 1
    assert (await market.quote("BSE_FO|1",now)) == snapshots["BSE_FO|1"]
    assert await market.quotes(keys,now) == snapshots and fetch.await_count == 1


@pytest.mark.asyncio
async def test_simultaneous_polls_coalesce_and_one_broken_master_isolated(monkeypatch):
    now = AT + 3_000
    market = m.ShadowMarket(db(), clock=lambda:now)
    book = contracts()
    async def master(symbol, day):
        if symbol == "SENSEX":
            raise ValueError("source unavailable")
        return book
    async def quote_batch(path, keys):
        await asyncio.sleep(0)
        return {"data":{k:full_quote(k,now)["data"]["display"] for k in keys}}
    mock = AsyncMock(side_effect=quote_batch)
    monkeypatch.setattr(market,"_master",master)
    monkeypatch.setattr(m,"_broker",mock)
    batch = ["NSE_FO|0","NSE_FO|1","BSE_FO|0"]
    first,second = await asyncio.gather(market.quotes(batch,now),market.quotes(batch,now))
    assert first == second and first["BSE_FO|0"]["reason"] == "contract_master_unavailable"
    assert first["NSE_FO|1"]["received_ms"] == now and mock.await_count == 1
    assert await market.quotes([],now) == {} and mock.await_count == 1
