"""Trusted-file boundary tests with invented dates, instruments and membership."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.option_engine import manifest
from app.option_engine.config import OPEN, SHARED_FLAG, Session
from app.option_engine.directional_data import frames
from app.option_engine.market import MarketCut
from app.option_engine.strategies.directional import evaluate
from tests.test_astra_directional import NIFTY, SENSEX, scenario
from tests.test_astra_directional_data import _cut
from tests.test_astra_shared_observer import database

pytestmark = pytest.mark.asyncio


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv(manifest.DIRECTORY, str(tmp_path))

    def make(s=NIFTY):
        _, source = scenario("S2", s)[-1]
        scope = dict(symbol=s.symbol, session=s.day, expiry=s.day)
        book = dict(**scope, known_ms=s.at(OPEN - 25), terms=source["terms"], future=source["future"])
        origin = dict(source="synthetic", version="v1", published_ms=s.at(OPEN - 35))
        keys = [s.study.segment[:3] + f"_EQ|INE000A0100{i}" for i in range(5)]
        payload = dict(
            **scope,
            schema=manifest.SCHEMA,
            basket=dict(**origin, adjusted=True, keys=keys, weights_bps=[1200, 935, 850, 456, 300]),
            cycle=dict(**origin, previous_expiry=source["cycle"]["previous_expiry"], keys=[]),
        )
        path = tmp_path / f"{s.symbol}-{s.day}.json"

        def save():
            path.write_text(json.dumps(payload), encoding="utf8")

        table = SimpleNamespace(find_one=AsyncMock(return_value=None), update_one=AsyncMock())
        db = SimpleNamespace(
            astra_directional_manifest=table,
            option_contracts=SimpleNamespace(find_one=AsyncMock(return_value=None)),
        )
        return SimpleNamespace(
            s=s,
            book=book,
            payload=payload,
            save=save,
            path=path,
            table=table,
            db=db,
            run=lambda clock=lambda: s.at(OPEN): manifest.prepare(db, s, book, clock),
        )

    return make


@pytest.mark.parametrize("name", ["basket", "cycle"])
@pytest.mark.parametrize("outcome", ["ACCEPTED", "PINNED", "MANIFEST_CONFLICT"])
async def test_first_upserts_racing_on_different_sections(setup, name, outcome):
    env = setup()
    known = env.s.at(OPEN - 5)
    # The other section inserted the document first. Projection returns only _id.
    winner = {"_id": f"{env.s.symbol}:{env.s.day}"}
    env.table.find_one.side_effect = [winner, {**winner, name: {}} if outcome == "PINNED" else None]
    env.table.update_one.side_effect = [
        DuplicateKeyError("concurrent insert"),
        SimpleNamespace(matched_count=int(outcome == "ACCEPTED")),
    ]
    assert await manifest.pin(env.db, env.s, env.book, name, env.payload[name], known, known) == outcome
    first, retry = env.table.update_one.await_args_list
    assert first.args == retry.args and first.kwargs == {"upsert": True}
    assert retry.kwargs == {"upsert": False}
    scope, mutation = retry.args
    assert scope[name] == {"$exists": False} and scope["expiry"] == env.book["expiry"]
    assert set(mutation["$set"]) == {name} and mutation["$max"] == {"known_ms": known}


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("arm", ["S2", "S6"])
async def test_preopen_inputs_reach_directional_signal(setup, s, arm):
    env = setup(s)
    env.save()
    assert await env.run() == {"basket": "ACCEPTED", "cycle": "ACCEPTED"}
    context = {}
    for call in env.table.update_one.await_args_list:
        scope, mutation = call.args
        context.update({k: scope[k] for k in ("symbol", "session", "expiry")})
        context.update(mutation["$set"])
        context.update(mutation["$max"])
    assert context["cycle"]["anchor"] == s.day
    assert context["known_ms"] == context["basket"]["known_ms"] == s.at(OPEN)
    assert context["cycle"]["published_ms"] < context["cycle"]["received_ms"] == s.at(OPEN)
    assert "volume_mode" not in context
    state = {}
    for minute, source in scenario(arm, s):
        if arm == "S6":
            for old, new in zip(source["basket"]["keys"], context["basket"]["keys"]):
                source["bars"][new] = source["bars"].pop(old)
            source["basket"] = context["basket"]
        stub = _cut(s, minute, source)
        for row in stub.db.candles_1m.rows:
            row["volume_mode"] = "minute_delta"
        cut = MarketCut(stub.db, s, minute, dict(env.book, terms=stub.terms), context)
        cut.spot_bars, cut.option_bars, cut.chain = stub.spot_bars, stub.option_bars, stub.chain
        data = (await frames(cut, {arm: state}))[arm]
        assert isinstance(data, dict), data
        state = evaluate(arm, s, minute, s.day, data, state)
    assert state["candidate"]["side"] == "CE"
    assert state["candidate"]["contract_key"].endswith("|" + s.day)


async def test_no_auto_activation_or_backdating(setup, monkeypatch):
    env = setup()
    env.save()
    monkeypatch.delenv(SHARED_FLAG)
    assert set((await env.run()).values()) == {"OFF"}
    monkeypatch.setenv(SHARED_FLAG, "1")
    opened = env.s.at(OPEN)
    assert set((await env.run(lambda: opened + 1)).values()) == {"OUTSIDE_PREOPEN"}
    assert set((await env.run(Mock(side_effect=[opened, opened + 1]))).values()) == {"LATE_MANIFEST"}
    assert set((await env.run(Mock(side_effect=[opened, opened - 1]))).values()) == {"LATE_MANIFEST"}
    monkeypatch.delenv(manifest.DIRECTORY)
    assert set((await env.run()).values()) == {"OFF"}
    env.table.update_one.assert_not_awaited()


@pytest.mark.parametrize(
    "field,value",
    [
        ("symbol", "SENSEX"),
        ("expiry", "2026-12-29"),
        ("session", "2026-12-21"),
        ("schema", "unknown"),
        ("volume_mode", "minute_delta"),
        ("known_ms", 123),
    ],
)
async def test_scope_and_authority(setup, field, value):
    env = setup()
    env.payload[field] = value
    env.save()
    assert set((await env.run()).values()) == {"WRONG_MANIFEST_SCOPE"}
    env.table.update_one.assert_not_awaited()


async def test_missing_corrupt_and_bounded_input(setup):
    env = setup()
    assert set((await env.run()).values()) == {"MISSING"}
    for raw, reason in (
        ("[", "INVALID_MANIFEST"),
        ('{"a":1,"a":2}', "DUPLICATE_MANIFEST_FIELD"),
        (" " * (manifest.MAX_BYTES + 1), "OVERSIZE_MANIFEST"),
    ):
        env.path.write_text(raw, encoding="utf8")
        assert set((await env.run()).values()) == {reason}
    env.table.update_one.assert_not_awaited()


@pytest.mark.parametrize(
    "change",
    [
        {"adjusted": False},
        {"adjusted": 1},
        {"source": ""},
        {"version": None},
        {"published_ms": NIFTY.at(OPEN) + 1},
        {"weights_bps": [10, 20, 10, 10, 10]},
        {"weights_bps": [5000] * 5},
        {"keys": ["NSE_EQ|INE000A01000"] * 5},
        {"keys": [f"BSE_EQ|INE000A0100{i}" for i in range(5)]},
        {"known_ms": 1},
    ],
)
async def test_basket_failure_is_independent(setup, change):
    env = setup()
    env.payload["basket"].update(change)
    env.save()
    result = await env.run()
    assert result["basket"] in {"INVALID_PROVENANCE", "INVALID_DATED_BASKET"}
    assert result["cycle"] == "ACCEPTED"
    env.table.update_one.assert_awaited_once()


@pytest.mark.parametrize(
    "change",
    [
        {"previous_expiry": "2026-12-20"},
        {"previous_expiry": NIFTY.day},
        {"previous_expiry": None},
        {"previous_expiry": "2026-12-15"},
        {"keys": ["NSE_FO|101|2026-12-29"]},
        {"keys": ["NSE_FO|101|2026-12-22"] * 2},
        {"anchor": "2026-12-18"},
    ],
)
async def test_cycle_failure_is_independent(setup, change):
    env = setup()
    env.payload["cycle"].update(change)
    env.save()
    result = await env.run()
    assert result["cycle"] in {"INVALID_PREVIOUS_EXPIRY", "INVALID_CYCLE_KEYS"}
    assert result["basket"] == "ACCEPTED"
    env.table.update_one.assert_awaited_once()


async def test_shifted_cycle_calendar_contradiction_and_delay(setup):
    env = setup(Session("NIFTY", "2026-12-29"))
    del env.payload["basket"]
    keys = [env.book["terms"][0]["contract_key"]]
    env.payload["cycle"].update(previous_expiry="2026-12-24", keys=keys)
    env.save()
    assert await env.run() == {"basket": "MISSING", "cycle": "ACCEPTED"}
    cycle = env.table.update_one.await_args.args[1]["$set"]["cycle"]
    assert cycle["anchor"] == "2026-12-28" and cycle["keys"] == keys
    env.db.option_contracts.find_one.assert_awaited_once_with(
        {"underlying": "NIFTY", "expiry_date": {"$gt": "2026-12-24", "$lt": "2026-12-29"}}, {"_id": 1}
    )
    env.db.option_contracts.find_one.return_value = {"_id": 1}
    assert (await env.run())["cycle"] == "INTERVENING_EXPIRY"
    env.db.option_contracts.find_one.return_value = None
    clock = Mock(side_effect=[env.s.at(OPEN), env.s.at(OPEN), env.s.at(OPEN) + 1])
    assert (await env.run(clock))["cycle"] == "LATE_MANIFEST"
    env.db.option_contracts.find_one.side_effect = PyMongoError()
    assert (await env.run())["cycle"] == "MANIFEST_UNAVAILABLE"
    env.table.update_one.assert_awaited_once()


async def test_first_writes_survive_concurrency_repair_and_restart(setup, database):
    env = setup()
    cycle = env.payload.pop("cycle")
    env.save()

    async def prepare(minute):
        return await manifest.prepare(database, env.s, env.book, lambda: env.s.at(minute))

    results = await asyncio.gather(*(prepare(OPEN - 5) for _ in range(4)))
    assert sorted(r["basket"] for r in results) == ["ACCEPTED", "PINNED", "PINNED", "PINNED"]
    env.payload["basket"]["version"] = "replacement"
    env.payload["cycle"] = cycle
    env.save()
    assert await prepare(OPEN) == {"basket": "PINNED", "cycle": "ACCEPTED"}
    env.path.unlink()
    assert await prepare(OPEN) == {"basket": "PINNED", "cycle": "PINNED"}
    rows = await database.astra_directional_manifest.find({}).to_list(length=3)
    assert len(rows) == 1
    row = rows[0]
    assert row["_id"] == "NIFTY:2026-12-22" and row["known_ms"] == env.s.at(OPEN)
    assert row["basket"]["known_ms"] == env.s.at(OPEN - 5)
    assert row["basket"]["version"] == "v1"
    assert row["cycle"]["known_ms"] == env.s.at(OPEN)
