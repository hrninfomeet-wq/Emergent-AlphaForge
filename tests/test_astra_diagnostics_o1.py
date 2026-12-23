"""Readiness and decision provenance with isolated Mongo and synthetic clocks."""

from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.option_engine import daily, live_view, local_fields, market, observer
from app.option_engine.config import OPEN
from app.option_engine.diagnostics import Diagnostics, category
from app.option_engine.observation_store import _transition, report
from app.option_engine.readiness import readiness
from app.option_engine.terms import MissingEvidence, stamp
from tests.test_astra_daily import enabled
from tests.test_astra_shared_observer import database, _blob, _packet, NIFTY, SENSEX


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
def test_verified_prefix_counts_only_new_checks_and_internal_holes(s):
    doc = dict(_id=observer.identity(s), version=observer.VERSION, steps=[], blocks={})
    state = {}
    for minute, code in ((610, "MISSING_TIMED_DELTA"), (611, None), (614, None),
                         (615, "NO_EXPANSION"), (616, None), (620, "WINDOW_BLOCKED")):
        packet = _packet(s, minute, **({"S1": code} if code else {}))
        state, step, blocks = _transition(s, state, packet)
        doc["steps"].append(step)
        doc["blocks"].update(blocks)
    report(s, doc, s.at(616), verify=True)

    def get(at):
        summary = live_view._project(s, at, doc, None, None)["diagnostics"]
        row = next(r for r in summary["rows"] if r["strategy"] == "S1")
        return row, summary["gaps"]["strict"]

    early, gaps = get(s.at(612))
    assert gaps == 0 and early["checks"] == early["data_gaps"] == 1
    row, gaps = get(s.at(622))
    assert gaps == 5 and row["checks"] == 3
    assert row["top_reason"] == "MISSING_TIMED_DELTA"
    assert row["data_gaps"] == row["restricted"] == row["no_setup"] == 1
    assert not row["signals"] and not row["other"]
    assert get(s.at(612)) == (early, 0)


def test_last_sample_separate_and_variant_scope():
    s = SENSEX
    stats = Diagnostics(s)
    sample = dict(as_of_ms=s.at(610), listed=4, oi_seen=2)
    for minute, evidence in ((610, sample), (615, None), (620, dict(as_of_ms=s.at(621)))):
        at = s.at(minute) + 10_000
        status = dict(reason="NO_RECLAIM", decision_ms=at)
        if minute != 610:
            status["variant"] = "separate"
        stats.observe(dict(minute=minute, decision_ms=at, strategies={"S2": status},
                           signals=[], evidence=evidence), True)
    summary = stats.summary()
    assert summary["last_sample"] == sample
    assert [(v.get("variant"), v["checks"]) for v in summary["rows"]] == [(None, 1), ("separate", 2)]
    assert summary["gaps"] == {"strict": 0, local_fields.MODE: 8}
    assert category("UNKNOWN_NEW_REASON") == category("PAIR_PINNED") == "other"
    assert category("NOT_EXPIRY_DAY") == "restricted"
    assert category("INSUFFICIENT_OI_DROP") == "no_setup"
    assert category("LOCAL_FEED_GAP") == "data_gaps"


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_master_must_finish_validation_by_open(database, monkeypatch, s):
    cut = s.at(OPEN)
    published = datetime.fromtimestamp((cut - 60_000) / 1000, timezone.utc)
    download = AsyncMock(return_value=SimpleNamespace(
        content=_blob(s), headers={"last-modified": format_datetime(published)}))
    monkeypatch.setattr(market, "_public", download)
    times = iter([cut - 1, cut + 1, cut + 2])
    row = await market.session_book(database, s, lambda: next(times))
    assert row["known_ms"] == cut + 1
    assert (await readiness(database, s, s.day, cut, None))["master"] == "MISSING"
    late = await readiness(database, s, s.day, cut + 1, None)
    assert late["master"] == "LATE" and late["master_known_ms"] == cut + 1
    await market.session_book(database, s, lambda: cut + 10_000)
    download.assert_awaited_once()


@pytest.mark.asyncio
async def test_section_clocks_survive_later_pin(database):
    s = SENSEX
    first, last = s.at(530), s.at(546)
    scope = dict(symbol=s.symbol, session=s.day, expiry=s.day)
    await database[market.BOOKS].insert_one(dict(scope, _id=f"market-v1:{s.symbol}:{s.day}", known_ms=first))
    await database.astra_directional_manifest.insert_one(dict(
        scope, _id=f"{s.symbol}:{s.day}", schema="astra-manifest-v1", known_ms=last,
        cycle=dict(known_ms=first), basket=dict(known_ms=last)))
    early = await readiness(database, s, s.day, last - 1, None)
    assert early["cycle"] and not early["basket"]
    assert (await readiness(database, s, s.day, last, None))["basket"]


@pytest.mark.asyncio
@pytest.mark.parametrize("exc,reason", [
    (TimeoutError(), "MASTER_TIMEOUT"),
    (MissingEvidence("STALE_MASTER"), "STALE_MASTER"),
    (ValueError("secret credential must not appear"), "MASTER_FETCH_OR_PARSE_FAILED"),
])
async def test_preparation_preserves_only_scoped_failure(database, enabled, exc, reason):
    s = SENSEX
    now = s.at(536)
    await daily.master_failure(database, s, exc, now)
    stored = await database[market.BOOKS].find_one({"_id": "failure:" + daily._key(s)})
    assert stamp(stored[market.PRUNE_FIELD]) > s.at(OPEN) and "secret" not in str(stored)
    checks = []
    for at in (now - 1, now):
        check = {}
        await daily._prepare(database, s, None, lambda: at, s.at(OPEN), check)
        checks.append(check)
    assert checks[0]["master"] == "MISSING"
    assert checks[1] == dict(master=reason, status="WAITING", master_failed_ms=now)
    await daily.master_failure(database, s, TimeoutError(), s.at(OPEN))
    assert (await database[market.BOOKS].find_one({"_id": stored["_id"]})) == stored


@pytest.mark.asyncio
@pytest.mark.parametrize("stale,minutes,reason", [
    (True, 1, "STALE_MASTER"), (False, 5, "MASTER_RATE_LIMITED"),
])
async def test_observer_preopen_retry_budget(database, enabled, monkeypatch, stale, minutes, reason):
    s = SENSEX
    times = []
    clock = [s.at(530) + observer._wake(530)]

    async def download(*args):
        times.append(clock[0])
        if stale:
            raise MissingEvidence("STALE_MASTER")
        error = RuntimeError("HTTP body does not belong in the journal")
        error.response = SimpleNamespace(status_code=429)
        raise error

    async def advance(target, *_):
        clock[0] = target

    monkeypatch.setattr(observer, "session_book", download)
    monkeypatch.setattr(observer, "now_ms", lambda: clock[0])
    monkeypatch.setattr(observer, "_until", advance)
    monkeypatch.setattr(observer, "shared_enabled", lambda: clock[0] < s.at(536) and len(times) < 2)
    await observer._watch(database, s.symbol)
    assert len(times) == 2 and times[1] - times[0] == minutes * 60_000
    row = await database[market.BOOKS].find_one({"_id": "failure:" + daily._key(s)})
    assert row["reason"] == reason and row["failed_ms"] == times[-1]
    assert "HTTP body" not in str(row)
    assert await database[market.BOOKS].count_documents({}) == 1
