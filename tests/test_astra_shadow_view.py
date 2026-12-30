"""S3 chart markers are one-way, as-of observations and never executable calls."""
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import AutoReconnect

from app.option_engine import s3_shadow, shadow_view
from app.option_engine.config import GRACE_MS, Session
from app.option_engine.market import BOOKS
from tests.test_astra_s3_pullback import contracts, window
from tests.test_astra_s3_shadow_mongo import M, _seed, database


S = Session("NIFTY", "2026-12-29")


def test_chart_reads_only_decision_evidence():
    clock, observed = S.at(M) + GRACE_MS, S.at(M) + s3_shadow.WAKE
    term = contracts(S, M, "CE")[0]["CE"]
    key = term["contract_key"]
    book = dict(contract_key=key, quote_ms=clock - 200, received_ms=clock - 100,
                bid_paise=1200, ask_paise=1205, bid_qty=100, ask_qty=100)
    setup = dict(minute=M, decision_ms=clock, observed_ms=observed, side="CE", term=term,
                 spot=window(S), books={key: book}, floor_paise=960)
    marker = shadow_view._marker(S, setup, observed)
    assert marker["premium"] == 12.05 and marker["spot"] == 105
    assert marker == shadow_view._marker(S, dict(setup, state="TRACKING", entry=99999), observed)
    for change in (dict(side="PE"), dict(term=dict(term, contract_key=key + "x")),
                   dict(term=dict(term, instrument_key="BSE_FO|1", contract_key="BSE_FO|1|" + S.day)),
                   dict(books={key: dict(book, received_ms=clock + 1)}),
                   dict(observed_ms=observed + 1), dict(decision_ms=clock - 1),
                   dict(observed_ms=observed - 1), dict(floor_paise=1200)):
        with pytest.raises(ValueError):
            shadow_view._marker(S, dict(setup, **change), observed)


@pytest.mark.asyncio
async def test_disabled_or_broken_read_never_blocks_main_view(monkeypatch):
    collection = AsyncMock()
    db = {s3_shadow.COLLECTION: collection}
    monkeypatch.setattr(s3_shadow, "enabled", lambda: False)
    assert await shadow_view.events(db, S, S.at(M+1)) == []
    monkeypatch.setattr(s3_shadow, "enabled", lambda: True)
    assert await shadow_view.events(db, S, S.at(M)) == []
    collection.find_one.assert_not_awaited()
    collection.find_one.side_effect = [AutoReconnect(), {"arms": {"pullback": {"setup": None}}}]
    for _ in range(2):
        assert await shadow_view.events(db, S, S.at(M+1)) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("s,side,lot", [(S, "CE", 65), (Session("SENSEX","2026-12-31"), "PE", 20)])
async def test_delayed_setup_only_visible_after_observation(database, monkeypatch, s, side, lot):
    db, reader = database
    key = await _seed(db, s, side, lot)
    start = s.at(M+2) + s3_shadow.WAKE
    observed = start + 30
    monkeypatch.setattr(s3_shadow, "now_ms", lambda: observed)
    assert await s3_shadow.checkpoint(db, s, start) == "SCANNING"
    assert await shadow_view.events(reader, s, observed-1) == []
    marker, = await shadow_view.events(reader, s, observed)
    assert marker["kind"] == marker["mode"] == "shadow" and marker["observation_only"] is True
    assert marker["signal_id"] is None and marker["variant"] == "controlled_pullback"
    assert marker["decision_ms"] == s.at(M)+GRACE_MS and marker["observed_ms"] == observed
    assert marker["side"] == side and marker["contract_key"] == key
    assert marker["strike"] == 100 and marker["premium"] == 12.05
    assert not {"state", "entry", "path", "net", "plan", "stop", "target"} & marker.keys()
    await s3_shadow.checkpoint(db, s, s.at(M+11)+s3_shadow.WAKE)
    assert await shadow_view.events(reader, s, observed) == [marker]
    journal = db[s3_shadow.COLLECTION]
    scope = {"_id": f"{s.symbol}:{s.day}"}
    original = await journal.find_one(scope)
    assert original["arms"]["pullback"]["setup"]["state"] == "SIMULATED_BOOKS"
    for change in ({"session": "2026-12-28"}, {"expiry": "2026-12-28"}, {"observation_only": False},
                   {"version": "unverified"}, {"arms.pullback.setup.observed_ms": None},
                   {"arms.compression": original["arms"]["pullback"], "arms.pullback.setup": None}):
        await journal.update_one(scope, {"$set": change})
        assert await shadow_view.events(reader, s, observed) == []
        await journal.replace_one(scope, original)
    assert set(await db.list_collection_names()) == {BOOKS, "candles_1m", s3_shadow.COLLECTION}
