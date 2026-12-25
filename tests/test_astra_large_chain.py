"""S2 backup for an expiry larger than a single full-quote response."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest

from app import upstox_client
from app.option_engine import snapshot_rank as rank, preopen_study
from app.option_engine.config import Session
from app.option_engine.market import BOOKS
from app.option_engine.terms import MissingEvidence
from tests.test_astra_shared_observer import database


def large_listing(s, expiry):
    terms, rows = [], []
    for i in range(268):
        strike = 70000 + i * 100
        row = dict(expiry=expiry, strike_price=strike, underlying_key=s.index_key)
        for side, field in (("CE", "call_options"), ("PE", "put_options")):
            token = f"{s.study.segment}|{90000+len(terms)}"
            row[field] = dict(instrument_key=token, market_data={"oi": len(terms)})
            terms.append(dict(symbol=s.symbol, expiry=expiry, strike=strike, side=side,
                              instrument_key=token, contract_key=token+"|"+expiry))
        rows.append(row)
    return terms, dict(status="success", data=rows)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["ok", "partial", "missing_oi", "wrong_leg", "wrong_expiry",
                                   "duplicate", "late", "busy"])
async def test_sensex_large_listing_uses_one_dated_chain_or_abstains(database, monkeypatch, case):
    s = Session("SENSEX", "2026-12-28")
    expiry, end = "2026-12-31", s.at(660)
    now = [end - 40_000]
    terms, payload = large_listing(s, expiry)
    common = dict(session=s.day, symbol=s.symbol, known_ms=s.at(540), expiry=expiry)
    await database[BOOKS].insert_one(dict(_id=f"market-v1:{s.symbol}:{s.day}", terms=terms, **common))
    await database.astra_directional_manifest.insert_one(dict(
        _id=f"{s.symbol}:{s.day}", schema="astra-manifest-v1",
        cycle=dict(variant=preopen_study.CYCLE, **common), **common))
    first = payload["data"][0]
    if case == "partial":
        first.pop("call_options")
    if case == "missing_oi":
        first["put_options"]["market_data"].clear()
    if case == "wrong_leg":
        first["put_options"], first["call_options"] = first["call_options"], first["put_options"]
    if case == "wrong_expiry":
        payload["data"][-1]["expiry"] = "2027-01-07"
    if case == "duplicate":
        payload["data"][-1] = first

    async def get(url, *, retry_429):
        assert retry_429 is False and urlsplit(url).path == "/v2/option/chain"
        assert parse_qs(urlsplit(url).query) == {"instrument_key": [s.index_key], "expiry_date": [expiry]}
        now[0] = end - (15_000 if case == "late" else 39_000)
        return payload

    reader = AsyncMock(side_effect=get)
    monkeypatch.setattr(rank, "preopen_study", lambda: True)
    monkeypatch.setattr(upstox_client, "_base_url", lambda: "https://unit.invalid")
    monkeypatch.setattr(upstox_client, "_authenticated_get", reader)
    monkeypatch.setattr(upstox_client, "market_read_pressure", lambda: (False, 90 if case == "busy" else 0))
    status = await rank.capture(database, s, 660, lambda: now[0])
    assert await rank.capture(database, s, 660, lambda: now[0]) is None
    assert reader.await_count == (0 if case == "busy" else 1)
    cut = SimpleNamespace(db=database, s=s, end=end, now=end+10_000, expiry=expiry,
                          local={}, master_ms=common["known_ms"])
    if case == "ok":
        assert status == "SEALED"
        result = await rank.read(cut, terms)
        assert result["schema"] == rank.SCHEMA
        assert list(rank.values(s, expiry, end, cut.now, terms, result).values()) == list(range(536))
        cut.local = None
        with pytest.raises(MissingEvidence):
            await rank.read(cut, terms)
        cut.local = {}
        await database[BOOKS].update_one({"status": "SEALED"}, {"$set": {"sealed_ms": end}})
    else:
        assert status != "SEALED"
    with pytest.raises(MissingEvidence):
        await rank.read(cut, terms)
