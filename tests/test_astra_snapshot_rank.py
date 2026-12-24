"""Recorded chain ranking and replay with no external service."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bson import BSON

from app.chain_snapshot import CHAIN_SOURCE, normalize_chain_response
from app.option_engine import snapshot_rank
from app.option_engine.config import GRACE_MS, MINUTE, Session
from app.option_engine.terms import MissingEvidence

pytestmark = pytest.mark.asyncio


def _cut(symbol="SENSEX", **wing):
    s = Session(symbol, "2026-12-23")
    expiry = "2026-12-24" if symbol == "SENSEX" else "2026-12-29"
    end = s.at(660)
    terms, rows = [], {}
    for strike, side, market in [(70000, "PE", wing), (82000, "CE", {"oi": 55}),
                                 (82000, "PE", {"oi": 9}), (90000, "CE", {"oi": 4})]:
        token = f"{s.study.segment}|{100 + len(terms)}"
        terms.append(dict(symbol=s.symbol, expiry=expiry, instrument_key=token, strike=strike,
                          side=side, contract_key=token + "|" + expiry))
        row = rows.setdefault(strike, dict(strike_price=strike, expiry=expiry, underlying_key=s.index_key))
        row["call_options" if side == "CE" else "put_options"] = dict(instrument_key=token, market_data=market)
    doc = normalize_chain_response(
        {"data": list(rows.values())}, instrument=s.symbol, captured_ts_ms=end - MINUTE, session_date=s.day
    )
    doc.update(requested_expiry_date=expiry, captured_at_ms=end - 500, received_at_ms=end + 100)
    doc = BSON.encode(doc).decode()
    db = SimpleNamespace(chain_snapshots=SimpleNamespace(find_one=AsyncMock(return_value=doc)))
    return SimpleNamespace(s=s, expiry=expiry, end=end, now=end + GRACE_MS, db=db, terms=terms, doc=doc)


def _replay(cut, rank):
    return snapshot_rank.values(cut.s, cut.expiry, cut.end, cut.now, cut.terms, rank)


@pytest.mark.parametrize("symbol", ["SENSEX", "NIFTY"])
async def test_single_snapshot_uses_true_clocks_and_preserves_explicit_zero_and_wings(symbol):
    cut = _cut(symbol, oi=0)
    assert cut.doc["strikes"][0]["pe"]["oi"] == 0.0
    rank = await snapshot_rank.read(cut, cut.terms)
    find = cut.db.chain_snapshots.find_one
    find.assert_awaited_once()
    query = find.await_args.args[0]
    assert query == dict(instrument=symbol, underlying_key=cut.s.index_key, source=CHAIN_SOURCE,
                         session_date=cut.s.day, expiry_date=cut.expiry, requested_expiry_date=cut.expiry,
                         captured_at_ms={"$gte": cut.end - 90_000, "$lte": cut.end},
                         received_at_ms={"$gte": cut.end - 90_000, "$lte": cut.now})
    assert find.await_args.kwargs["sort"][0] == ("captured_at_ms", -1)
    assert rank["captured_at_ms"] == cut.end - 500 and rank["received_at_ms"] == cut.end + 100
    assert all("oi_updated_ms" not in leg for leg in rank["legs"])
    cut.doc.clear()
    values = _replay(cut, json.loads(json.dumps(rank)))
    assert values == {t["contract_key"]: v for t, v in zip(cut.terms, [0, 55, 9, 4])}
    assert all(type(v) is int for v in values.values())
    find.assert_awaited_once()


@pytest.mark.parametrize("market", [{}, {"oi": None}, {"oi": False}, {"oi": "bad"}, {"oi": float("nan")}])
async def test_missing_or_invalid_vendor_oi_is_never_a_zero(market):
    cut = _cut(**market)
    assert cut.doc["strikes"][0]["pe"]["oi"] is None
    with pytest.raises(MissingEvidence, match="INVALID_RANK_OI"):
        await snapshot_rank.read(cut, cut.terms)


@pytest.mark.parametrize("oi", [False, "0", -1, 0.5, float("inf"), 2**53])
async def test_invalid_stored_oi(oi):
    cut = _cut(oi=1)
    cut.doc["strikes"][0]["pe"]["oi"] = oi
    with pytest.raises(MissingEvidence, match="INVALID_RANK_OI"):
        await snapshot_rank.read(cut, cut.terms)


@pytest.mark.parametrize("capture,receipt", [(-90_000, -90_000), (0, GRACE_MS)])
async def test_clock_limits_are_inclusive(capture, receipt):
    cut = _cut(oi=1)
    cut.doc.update(captured_at_ms=cut.end + capture, received_at_ms=cut.end + receipt)
    rank = await snapshot_rank.read(cut, cut.terms)
    assert len(_replay(cut, rank)) == len(cut.terms)


@pytest.mark.parametrize("capture,receipt", [(-90_001, -90_000), (1, 2), (-100, -101), (0, GRACE_MS + 1)])
async def test_rejects_wrong_clocks_on_ingest_and_replay(capture, receipt):
    cut = _cut(oi=1)
    rank = await snapshot_rank.read(cut, cut.terms)
    clocks = dict(captured_at_ms=cut.end + capture, received_at_ms=cut.end + receipt)
    cut.doc.update(clocks)
    with pytest.raises(MissingEvidence, match="STALE_RANK_SNAPSHOT"):
        await snapshot_rank.read(cut, cut.terms)
    with pytest.raises(MissingEvidence, match="STALE_RANK_SNAPSHOT"):
        _replay(cut, dict(rank, **clocks))


async def test_incomplete_duplicate_wrong_side_or_extra_legs_cannot_be_spliced():
    for corrupt in ("missing", "duplicate", "wrong_side", "extra", "strike", "token"):
        cut = _cut(oi=0)
        low, center, high = cut.doc["strikes"]
        if corrupt == "missing":
            low["pe"] = None
        elif corrupt == "duplicate":
            high["strike"] = low["strike"]
        elif corrupt == "wrong_side":
            center["ce"], center["pe"] = center["pe"], center["ce"]
        elif corrupt == "extra":
            high["pe"] = dict(instrument_key="BSE_FO|888", oi=0)
        elif corrupt == "strike":
            center["strike"] += 1
        else:
            high["ce"]["instrument_key"] = center["ce"]["instrument_key"]
        with pytest.raises(MissingEvidence):
            await snapshot_rank.read(cut, cut.terms)
        cut.db.chain_snapshots.find_one.assert_awaited_once()


async def test_replay_checks_all_scope_fields_identity_and_seal():
    cut = _cut(oi=0)
    rank = await snapshot_rank.read(cut, cut.terms)
    for field in ("schema", "source", "instrument", "underlying_key", "session_date", "expiry_date",
                  "requested_expiry_date", "strike_count", "end_ms"):
        with pytest.raises(MissingEvidence):
            _replay(cut, {**rank, field: None})
    for field, bad in [("contract_key", "BSE_FO|123"), ("side", "CE"), ("strike_paise", 70000), ("oi", None)]:
        leg = {**rank["legs"][0], field: bad}
        with pytest.raises(MissingEvidence):
            _replay(cut, dict(rank, legs=[leg, *rank["legs"][1:]]))
    for when in (cut.end - 1, cut.end, cut.end + GRACE_MS + 1):
        cut.now = when
        with pytest.raises(MissingEvidence):
            _replay(cut, rank)
    cut.now = cut.end + GRACE_MS
    cut.terms[0] = cut.terms[1]
    with pytest.raises(MissingEvidence):
        _replay(cut, rank)


async def test_bson_round_trip_for_a_large_integral_count():
    cut = _cut(oi=2**32)
    rank = await snapshot_rank.read(cut, cut.terms)
    saved = BSON.encode(rank).decode()
    assert _replay(cut, saved)[cut.terms[0]["contract_key"]] == 2**32


async def test_both_expiries_and_dated_terms_are_rechecked_after_query():
    cut = _cut(oi=0)
    for field in ("expiry_date", "requested_expiry_date"):
        cut.doc[field] = "2026-12-31"
        with pytest.raises(MissingEvidence, match="INVALID_RANK_SCOPE"):
            await snapshot_rank.read(cut, cut.terms)
        cut.doc[field] = cut.expiry
    for field, bad in (("symbol", "NIFTY"), ("expiry", "2026-12-31"), ("strike_paise", 123)):
        terms = [{**cut.terms[0], field: bad}, *cut.terms[1:]]
        with pytest.raises(MissingEvidence, match="INVALID_RANK_TERM"):
            await snapshot_rank.read(cut, terms)


async def test_no_snapshot_or_unavailable_reader():
    cut = _cut()
    find = cut.db.chain_snapshots.find_one
    find.return_value = None
    with pytest.raises(MissingEvidence, match="NO_RANK_SNAPSHOT"):
        await snapshot_rank.read(cut, cut.terms)
    find.side_effect = TimeoutError()
    with pytest.raises(MissingEvidence, match="RANK_READ_UNAVAILABLE"):
        await snapshot_rank.read(cut, cut.terms)


def _quotes(cut):
    from datetime import datetime
    from app.option_engine.config import IST

    when = datetime.fromtimestamp((cut.end - 40_000) / 1000, IST).isoformat()
    return dict(status="success", data={
        str(i): dict(instrument_token=t["instrument_key"], oi=i, timestamp=when)
        for i, t in enumerate(cut.terms)
    })


async def test_full_quote_rank_is_one_whole_response_with_real_zero_and_real_clocks():
    cut = _cut("NIFTY", oi=99)
    cut.doc["strikes"][0]["pe"] = None
    with pytest.raises(MissingEvidence, match="INCOMPLETE_RANK_SNAPSHOT"):
        await snapshot_rank.read(cut, cut.terms)
    row = snapshot_rank.from_quotes(cut.s, cut.expiry, cut.end, cut.terms, _quotes(cut),
                                    cut.end - 41_000, cut.end - 39_000)
    assert list(_replay(cut, BSON.encode(row).decode()).values()) == [0, 1, 2, 3]
    assert all("oi_updated_ms" not in leg for leg in row["legs"])
    for field, value in (("source", CHAIN_SOURCE), ("schema", snapshot_rank.SCHEMA),
                         ("received_at_ms", cut.end + 1), ("captured_at_ms", cut.end - 91_000)):
        with pytest.raises(MissingEvidence):
            _replay(cut, dict(row, **{field: value}))


@pytest.mark.parametrize("issue", ["partial", "extra", "duplicate", "unknown", "null", "boolean",
                                   "stale", "future", "undated"])
async def test_full_quotes_fail_closed(issue):
    cut = _cut(oi=0)
    payload = _quotes(cut)
    rows = payload["data"]
    if issue == "partial":
        rows.pop("0")
    elif issue == "extra":
        rows["extra"] = rows["0"]
    else:
        rows["0"].update({
            "duplicate": dict(instrument_token=rows["1"]["instrument_token"]),
            "unknown": dict(instrument_token="NSE_FO|1111"),
            "null": dict(oi=None), "boolean": dict(oi=True),
            "stale": dict(timestamp="2026-12-23T09:01:00+05:30"),
            "future": dict(timestamp="2026-12-23T11:00:01+05:30"),
            "undated": dict(timestamp="2026-12-23T10:59:20"),
        }[issue])
    with pytest.raises(MissingEvidence):
        snapshot_rank.from_quotes(cut.s, cut.expiry, cut.end, cut.terms, payload,
                                  cut.end - 41_000, cut.end - 39_000)


@pytest.mark.parametrize("case", ["missing", "incomplete", "complete", "wrong_master", "strict", "late_seal",
                                  "late", "partial", "unprepared", "outside", "oversize", "cooldown"])
async def test_pre_cut_rank_capture_is_single_scoped_and_budgeted(monkeypatch, case):
    import asyncio
    from urllib.parse import parse_qs, urlsplit
    from uuid import uuid4

    from motor.motor_asyncio import AsyncIOMotorClient
    from tests import disposable_mongo_url
    from app import upstox_client
    from app.option_engine import preopen_study
    from app.option_engine.market import BOOKS

    client = AsyncIOMotorClient(disposable_mongo_url())
    db = client["test_rank_" + uuid4().hex]
    cut = _cut("NIFTY", oi=99)
    cut.db = db
    cut.local = {}
    cut.master_ms = cut.s.at(540)
    now = [cut.end - 40_000]
    monkeypatch.setattr(snapshot_rank, "preopen_study", lambda: True)
    monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (False, 60 if case == "cooldown" else 0))
    monkeypatch.setattr(upstox_client, "_base_url", lambda: "https://unit.invalid")
    payload = _quotes(cut)
    if case == "partial":
        payload["data"].pop("0")

    async def get(url, *, retry_429):
        assert not retry_429
        assert urlsplit(url).path == "/v2/market-quote/quotes"
        assert parse_qs(urlsplit(url).query)["instrument_key"] == [",".join(t["instrument_key"] for t in cut.terms)]
        now[0] = cut.end - (15_000 if case == "late" else 39_000)
        return payload

    provider = AsyncMock(side_effect=get)
    monkeypatch.setattr(upstox_client, "_authenticated_get", provider)
    try:
        if case == "outside":
            now[0] = cut.end - 14_999
        if case == "oversize":
            cut.terms *= 126
        common = dict(symbol=cut.s.symbol, session=cut.s.day, expiry=cut.expiry, known_ms=cut.master_ms)
        await db[BOOKS].insert_one(dict(_id=f"market-v1:NIFTY:{cut.s.day}", terms=cut.terms, **common))
        if case != "unprepared":
            await db.astra_directional_manifest.insert_one(dict(
                _id=f"NIFTY:{cut.s.day}", schema="astra-manifest-v1",
                cycle=dict(variant=preopen_study.CYCLE, **common), **common))
        if case in ("incomplete", "complete"):
            cut.doc.update(captured_at_ms=cut.end - 60_000, received_at_ms=cut.end - 59_000)
            if case == "incomplete":
                cut.doc["strikes"][0]["pe"] = None
            await db.chain_snapshots.insert_one(cut.doc)
        attempts = await asyncio.gather(*(snapshot_rank.capture(db, cut.s, 660, lambda: now[0]) for _ in range(2)))
        assert sum(bool(x) for x in attempts) <= 1
        if case in ("unprepared", "outside", "oversize", "cooldown", "complete"):
            provider.assert_not_awaited()
        else:
            provider.assert_awaited_once()
        if case == "strict":
            cut.local = None
        if case == "wrong_master":
            cut.master_ms += 1
        if case == "late_seal":
            await db[BOOKS].update_one({"status": "SEALED"}, {"$set": {"sealed_ms": cut.end}})
        if case in ("missing", "incomplete", "complete"):
            rank = await snapshot_rank.read(cut, cut.terms)
            if case == "complete":
                assert rank["source"] == CHAIN_SOURCE
                assert "CHAIN_COMPLETE" in attempts
            else:
                assert "SEALED" in attempts
                assert rank["source"] == snapshot_rank.QUOTE_SOURCE
                assert list(_replay(cut, rank).values()) == [0, 1, 2, 3]
                if case == "missing":
                    await db.chain_snapshots.insert_one(cut.doc)
                    assert (await snapshot_rank.read(cut, cut.terms))["source"] == CHAIN_SOURCE
        else:
            with pytest.raises(MissingEvidence):
                await snapshot_rank.read(cut, cut.terms)
    finally:
        await client.drop_database(db.name)
        client.close()


async def test_rank_watcher_uses_both_indices_once_per_pre_cut_window(monkeypatch):
    from app.option_engine import coordinator

    s = _cut().s
    moments = [s.at(580) - 41_000, s.at(585) - 40_000, s.at(585) - 35_000,
               s.at(590) - 15_000, s.at(865) - 45_000, s.at(870) - 45_000]
    async def advance(_):
        moments.pop(0)

    monkeypatch.setattr(snapshot_rank, "preopen_study", lambda: bool(moments))
    monkeypatch.setattr(coordinator, "now_ms", lambda: moments[0])
    monkeypatch.setattr(snapshot_rank.asyncio, "sleep", advance)
    capture = AsyncMock()
    monkeypatch.setattr(snapshot_rank, "capture", capture)
    await snapshot_rank.run(object())
    assert [(call.args[1].symbol, call.args[2]) for call in capture.await_args_list] == [
        ("NIFTY", 585), ("SENSEX", 585), ("NIFTY", 865), ("SENSEX", 865)
    ]
