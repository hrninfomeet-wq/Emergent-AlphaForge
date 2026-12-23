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
