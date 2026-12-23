"""Isolated rehearsal of two optional studies. No broker access or production dates at runtime."""

import hashlib
import json

import pytest

from app.option_engine import live_view, local_ws, manifest, market_inputs, observer, preopen_study, readiness
from app.option_engine.config import FLAG, OPEN, SHARED_FLAG, SHARED_JOURNAL, Session, preopen_study as enabled
from app.option_engine.observation_store import report
from tests.test_astra_directional import SENSEX as S, scenario
from tests.test_astra_directional_data import _cut
from tests.test_astra_local_matrix import _feed, _push
from tests.test_astra_phase_j_signals import _seed
from tests.test_astra_shared_observer import database

pytestmark = pytest.mark.asyncio
PREV = Session("SENSEX", "2026-12-23")
STUDY = "ALPHAFORGE_ASTRA_PREOPEN_STUDY"


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv(FLAG, "0")
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv(manifest.DIRECTORY, str(tmp_path))
    for setting in ("LOCAL_WS", "MARKET_INPUTS", "LIVE_VIEW"):
        monkeypatch.setenv("ALPHAFORGE_ASTRA_" + setting, "1")
    monkeypatch.delenv(STUDY, raising=False)
    assert not enabled()
    monkeypatch.setenv(STUDY, "1")
    assert enabled()
    return tmp_path


async def _stage(db, root, name="S2", side="CE", bad=""):
    last, frame = scenario(name, S, S.day, side)[-1]
    cut = _cut(S, last, frame)
    for t in cut.terms:
        t["strike_paise"] = t["strike"] * 100
    book = await _seed(db, S, cut, cut.spot_bars.return_value, cut.option_bars.return_value)
    keys = [f"NSE_EQ|INE000A01{i:03d}" for i in range(30)]
    membership_id = f"{PREV.day}:{S.symbol}"
    await db.shadow_index_membership.insert_one(dict(
        _id=membership_id, symbol=S.symbol, session_date=PREV.day,
        keys=["BSE_EQ|" + k.split("|")[1] for k in keys], observed_ms=PREV.at(571),
    ))
    cash = keys[:5]
    mapping = dict(zip(frame.get("basket", {}).get("keys", []), cash))
    support = cut.db.candles_1m.rows
    for row in support:
        row.update(volume_mode="minute_delta", instrument=mapping.get(row["instrument"], row["instrument"]))
    if bad == "cash_gap":
        support.pop()
    await db.candles_1m.insert_many(support)
    if name == "S2":
        chain = cut.chain.return_value
        for row in chain["strikes"]:
            for leg in ("ce", "pe"):
                row[leg].pop("oi_updated_ms")
        # Distant wings can have explicit zero while the trigger requires positive WS observations.
        chain["strikes"][-1]["ce"]["oi"] = 0
        chain["strikes"][-1]["pe"]["oi"] = 0
        await db.chain_snapshots.insert_one(chain)
    scope = dict(symbol=S.symbol, session=S.day, expiry=S.day)
    origin = dict(source="synthetic", version="fixture-1", published_ms=PREV.at(1100))
    evidence = dict(**scope, schema=preopen_study.CYCLE, previous_expiry="2026-12-22", contracts={})
    for t in cut.terms[:6]:
        minutes = [[PREV.at(m), 10000, 10050, 9950, 10000, 200000] for m in range(OPEN, 945)]
        for row in minutes[10:15]:
            row[1:] = [1, 1, 1, 1, 0]
        if bad == "missing":
            minutes.pop()
        if bad == "duplicate":
            minutes[1] = minutes[0]
        evidence["contracts"][t["contract_key"]] = dict(
            side=t["side"], strike_paise=t["strike_paise"] + int(bad == "identity"),
            days={PREV.day: dict(minutes=minutes, downloaded_ms=PREV.at(944 if bad == "forming" else 1020))},
        )
    body = json.dumps(evidence).encode()
    path = root / f"{S.symbol}-{S.day}.history.json"
    if bad != "absent":
        path.write_bytes(body + (b" " if bad == "tampered" else b""))
    basket = dict(**origin, keys=cash, membership_id=membership_id, variant=preopen_study.CASH,
                  actions_checked_ms=PREV.at(1030))
    if bad == "member":
        basket["keys"][-1] = "NSE_EQ|INE000A01999"
    cycle = dict(**origin, keys=sorted(evidence["contracts"]), previous_expiry=evidence["previous_expiry"],
                 preopen_sha256=hashlib.sha256(body).hexdigest())
    header = dict(schema=manifest.SCHEMA, **scope, basket=basket, cycle=cycle)
    (root / f"{S.symbol}-{S.day}.json").write_text(json.dumps(header), encoding="utf8")
    return book, last


@pytest.mark.parametrize("bad,reason", [
    ("missing", "INCOMPLETE_PRIOR_SESSION"), ("duplicate", "WRONG_PRIOR_MINUTE"),
    ("identity", "WRONG_PRIOR_CONTRACT"), ("forming", "INVALID_HISTORY_CLOCK"),
    ("tampered", "HISTORY_DIGEST_MISMATCH"), ("absent", "MANIFEST_UNAVAILABLE"),
    ("member", "UNVERIFIED_FIXED_CASH"),
])
async def test_bad_section_isolated(database, configured, bad, reason):
    book, _ = await _stage(database, configured, bad=bad)
    statuses = await manifest.prepare(database, S, book, lambda: S.at(OPEN))
    assert statuses == ({"cycle": "ACCEPTED", "basket": reason} if bad == "member"
                        else {"cycle": reason, "basket": "ACCEPTED"})


async def test_default_off_and_never_import_after_open(database, configured, monkeypatch):
    book, _ = await _stage(database, configured)
    assert set((await manifest.prepare(database, S, book, lambda: S.at(OPEN) + 1)).values()) == {"OUTSIDE_PREOPEN"}
    monkeypatch.delenv(STUDY)
    result = await manifest.prepare(database, S, book, lambda: S.at(OPEN))
    assert result == {"cycle": "INVALID_PREOPEN_STUDY", "basket": "INVALID_FIXED_CASH"}
    assert await database.astra_directional_manifest.count_documents({}) == 0


@pytest.mark.parametrize("name,side,bad", [
    ("S2", "CE", ""), ("S2", "PE", ""), ("S2", "CE", "gap"),
    ("S6", "CE", ""), ("S6", "PE", ""), ("S6", "PE", "cash_gap"),
])
async def test_local_observer_replay_and_chart_identity(database, configured, monkeypatch, name, side, bad):
    db = database
    book, last = await _stage(db, configured, name, side, bad)
    assert set((await manifest.prepare(db, S, book, lambda: S.at(OPEN))).values()) == {"ACCEPTED"}
    assert set((await manifest.prepare(db, S, book, lambda: S.at(OPEN))).values()) == {"PINNED"}
    ready = await readiness.readiness(db, S, S.day, S.at(OPEN), None)
    assert ready["fixed_cash"] and ready["preopen_cycle"] and not ready["basket"] and not ready["cycle"]
    plan = await market_inputs.plan(db, S, OPEN + 1)
    assert len([k for k in plan["tokens"] if k.startswith("NSE_EQ|")]) == 5
    assert len([k for k in plan["tokens"] if k.startswith("BSE_FO|")]) == 7  # six options and future
    if name == "S2":
        tracker = local_ws.Tracker(S, book)
        for m, values in _feed(S, name, side):
            if bad == "gap" and m == last - 3:
                tracker.gap()
            # Leave the remote wings completely absent from the local feed.
            _push(tracker, S, dict(list(values.items())[:6]), S.at(m))
            if m % 5 == 0:
                await local_ws.seal(db, tracker, S.at(m), clock=lambda: S.at(m) + 10)
    scope = observer.identity(S, local=True)
    for minute in range(last - (5 if name == "S6" else 1), last + 1):
        clock = S.at(minute) + observer._wake(minute)
        assert await observer.observe_once(db, S, book, clock=lambda: clock)
        assert not await observer.observe_once(db, S, book, clock=lambda: clock)
        if minute == last - 1:
            prev = report(S, await db[SHARED_JOURNAL].find_one({"_id": scope}), clock, local=True)
    strict = await db[SHARED_JOURNAL].find_one({"_id": observer.identity(S)})
    assert not report(S, strict, clock, verify=True)["signals"]
    saved = await db[SHARED_JOURNAL].find_one({"_id": scope})
    view = live_view._project(S, clock, strict, saved, None)
    monkeypatch.delenv(STUDY)
    assert report(S, saved, clock - 1, local=True, verify=True) == prev
    result = report(S, saved, clock, local=True, verify=True)
    status = result["strategies"][name]
    assert status["variant"] == preopen_study.VARIANTS[name]
    if bad:
        assert not result["signals"]
        assert status["reason"] == ("LOCAL_FEED_GAP" if name == "S2" else "MISSING_MEMBER_PREFIX")
        return
    assert result["signals"] == [status], status
    (event,) = [e for e in view["events"] if e["kind"] == "signal"]
    assert event["id"] == status["signal_id"] == f"{scope}:{last}:{name}:{side}"
    assert event["variant"] == status["variant"] and event["decision_ms"] == clock
    assert event["contract_key"] == status["contract_key"] and event["instrument_key"].startswith("BSE_FO|")
