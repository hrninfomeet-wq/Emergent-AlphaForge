"""Readiness reports availability without changing strategy admission."""

import pytest

from app.option_engine.config import OPEN, Session
from app.option_engine.market import BOOKS
from app.option_engine.policy import WINDOWS
from app.option_engine.preopen_study import CYCLE
from app.option_engine.readiness import readiness
from app.option_engine.snapshot_rank import QUOTE_LIMIT
from tests.test_astra_shared_observer import database

S = Session("SENSEX", "2026-12-28")
EXPIRY = "2026-12-31"


@pytest.fixture(autouse=True)
def local_inputs(monkeypatch):
    for flag in ("OBSERVER", "LOCAL_WS", "MARKET_INPUTS", "PREOPEN_STUDY", "LIVE_VIEW", "CHART_WATCH",
                 "TICK_WATCH", "ADAPTIVE_INPUTS"):
        monkeypatch.setenv("ALPHAFORGE_ASTRA_" + flag, "1")
    monkeypatch.delenv("ALPHAFORGE_ASTRA_DAILY_PREP", raising=False)


async def book(db, known, size):
    terms = [dict(contract_key=f"BSE_FO|{i}|{EXPIRY}") for i in range(size)]
    await db[BOOKS].insert_one(dict(_id=f"market-v1:{S.symbol}:{S.day}", symbol=S.symbol, session=S.day,
                                    expiry=EXPIRY, known_ms=known, terms=terms))
    return terms[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("recovery", [True, False])
async def test_late_master_only_mentions_local_s1_when_recovery_enabled(database, monkeypatch, recovery):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_TICK_WATCH", "1" if recovery else "0")
    await book(database, S.at(OPEN) + 1, 536)
    status = await readiness(database, S, EXPIRY, S.at(600), None)
    assert status["master"] == "LATE" and not status["cycle"] and not status["basket"]
    assert any("Local S1 can resume" in n for n in status["notes"]) is recovery
    assert any("S2" in n and "S6" in n for n in status["notes"])
    assert "s2_quote_limit_exceeded" not in status


@pytest.mark.asyncio
@pytest.mark.parametrize("listed,adaptive,study,minute,warning", [
    (QUOTE_LIMIT, True, True, OPEN, False),
    (QUOTE_LIMIT + 1, True, True, OPEN, True),
    (536, True, True, 600, True),
    (536, False, True, 600, False),
    (536, True, False, 600, False),
    (536, True, True, WINDOWS["S2"][1], False),
])
async def test_s2_fallback_counts_all_listings_only_for_active_study(
    database, monkeypatch, listed, adaptive, study, minute, warning,
):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_ADAPTIVE_INPUTS", "1" if adaptive else "0")
    term = await book(database, S.at(OPEN - 2), listed)
    known = S.at(OPEN - 1)
    await database.astra_directional_manifest.insert_one(
        dict(_id=f"{S.symbol}:{S.day}", schema="astra-manifest-v1", symbol=S.symbol, session=S.day,
             expiry=EXPIRY, known_ms=known, cycle=dict(known_ms=known, variant=CYCLE if study else None)))
    early = await readiness(database, S, EXPIRY, known - 1, None)
    assert not early["preopen_cycle"] and "s2_quote_limit_exceeded" not in early
    visible = {term["contract_key"]: []}
    status = await readiness(database, S, EXPIRY, S.at(minute), None, master_out=visible)
    assert visible[term["contract_key"]] == [term]
    assert status["preopen_cycle"] is study and status["cycle"] is not study
    assert status.get("s2_quote_limit_exceeded", False) is warning
    assert any("backup quote limit" in n and str(listed) in n and str(QUOTE_LIMIT) in n
               for n in status["notes"]) is warning
