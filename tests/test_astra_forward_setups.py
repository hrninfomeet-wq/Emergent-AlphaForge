"""Paper experiments use a disposable journal and never modify ASTRA signal stores."""

import asyncio
from datetime import date, datetime

import httpx
import pytest
from fastapi import FastAPI

from app.option_engine import config, forward_setups as paper, market_inputs
from app.option_engine.config import GRACE_MS, OPEN, Session
from app.option_engine.market import BOOKS
from app.option_engine.terms import MissingEvidence
from app.routers import astra_lab
from tests.test_astra_s3_shadow_mongo import database

DAY = "2026-12-28"
FIRST = 575
RULES = [
    dict(id="fast", label="Minute", interval_minutes=1, symbols=["NIFTY"]),
    dict(id="slow", label="Five", interval_minutes=5, symbols=["NIFTY", "SENSEX"]),
]


@pytest.fixture(autouse=True)
def trials(monkeypatch):
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    monkeypatch.setattr(paper.forward_trials, "RULES", RULES)
    calls = []

    def signals(m, spot, terms, options):
        calls.append((m, spot, options))
        assert set(spot) == set(range(556, m + 1))
        assert all(set(series) == set(range(m - 4, m + 1)) for series in options.values())
        assert set(options) == {term["contract_key"] for term in terms[:2]}
        t = terms[0] if terms[0]["symbol"] == "NIFTY" else terms[1]
        key = t["contract_key"]
        return [
            dict(
                rule_id=r["id"],
                contract_key=key,
                side=t["side"],
                reason="Synthetic",
                spot=spot[m]["close"],
                premium=options[key][m]["close"],
                stop=800,
                target=1400,
            )
            for r in RULES
        ]

    monkeypatch.setattr(paper.forward_trials, "signals", signals)
    return calls


def candle(s, m, close=10025):
    return dict(
        instrument=s.symbol,
        instrument_key=s.index_key,
        ts=s.at(m - 1),
        bar_end_ms=s.at(m),
        available_ms=s.at(m) + 500,
        bar_status="final",
        open=close,
        high=close,
        low=close,
        close=close,
        volume=0,
    )


async def seed(db, s, last=580):
    expiry = "2026-12-29" if s.symbol == "NIFTY" else "2026-12-31"
    known = s.at(OPEN - 1)
    terms = []
    for i in range(4):
        token = s.study.segment + "|" + str(1000 + i)
        strike = 10000 if i < 2 else 10050
        terms.append(
            dict(
                symbol=s.symbol,
                instrument_key=token,
                contract_key=token + "|" + expiry,
                expiry=expiry,
                strike=strike,
                strike_paise=strike * 100,
                side=("CE", "PE")[i % 2],
                tick_paise=5,
                lot_size=20,
            )
        )
    docs = [
        dict(
            _id=f"market-v1:{s.symbol}:{s.day}",
            symbol=s.symbol,
            session=s.day,
            expiry=expiry,
            known_ms=known,
            future=None,
            terms=terms,
        )
    ]
    for m in range(last - 9, last + 1):
        bars = {
            t["contract_key"]: dict(
                key=t["contract_key"],
                final=True,
                end_ms=s.at(m),
                received_ms=s.at(m) + 4000,
                open=995,
                high=1010,
                low=985,
                close=1000,
                volume=10,
            )
            for t in terms[:2]
        }
        docs.append(
            dict(
                _id=market_inputs._key(s, m),
                symbol=s.symbol,
                session=s.day,
                expiry=expiry,
                source=market_inputs.SOURCE,
                master_ms=known,
                minute=m,
                requested_ms=s.at(m) + 3000,
                received_ms=s.at(m) + 4000,
                bars=bars,
            )
        )
    await db[BOOKS].insert_many(docs)
    await db.candles_1m.insert_many([candle(s, m) for m in range(556, last + 1)])
    return terms


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", ["NIFTY", "SENSEX"])
async def test_atomic_scoped_cuts_and_api(database, trials, monkeypatch, symbol):
    db, restart = database
    s = Session(symbol, DAY)
    terms = await seed(db, s)
    fast, slow = s.at(576) + paper.WAKE, s.at(580) + paper.WAKE
    expected = "OBSERVED" if symbol == "NIFTY" else "IDLE"
    assert await paper.check(db, s, lambda: fast) == expected
    if expected == "IDLE":
        assert not trials
    assert not (await paper.load(db, s, fast - 1))["events"]
    races = await asyncio.gather(*(paper.check(d, s, lambda: slow) for d in (db, restart)))
    assert sorted(races) == ["ALREADY_RECORDED", "OBSERVED"]
    assert await paper.check(restart, s, lambda: slow + 500) == "ALREADY_RECORDED"
    doc = await db[paper.COLLECTION].find_one({"_id": paper.identity(s)})
    assert doc["observation_only"] and 0 < (doc["expires_at"].date() - date.fromisoformat(s.day)).days <= 55
    assert not await db[config.SHARED_JOURNAL].count_documents({})
    assert not await db[config.COLLECTION].count_documents({})
    app = FastAPI()
    app.include_router(astra_lab.api, prefix="/api")
    monkeypatch.setattr(astra_lab, "get_db", lambda: restart)

    class Clock:
        @staticmethod
        def now(tz):
            return datetime.fromtimestamp((slow + 5) / 1000, tz)

    monkeypatch.setattr(astra_lab, "datetime", Clock)
    path = "/api/option-engine/lab/experiments"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        p = dict(symbol=s.symbol, session=s.day)
        response = await client.get(path, params=p)
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        body = response.json()
        assert body["as_of_ms"] == slow + 5 and body["status"] == "ENABLED"
        assert body["rules"] == [r for r in RULES if symbol in r["symbols"]]
        assert [e["rule_id"] for e in body["events"]] == doc["used"]
        event = body["events"][-1]
        term = terms[0 if symbol == "NIFTY" else 1]
        assert all(
            event[k] == term[k] for k in ("instrument_key", "contract_key", "expiry", "side", "strike")
        )
        assert event["decision_ms"] == slow and event["valid_until_ms"] == slow + 60000
        assert event["entry"] == event["premium"] == 10 and event["spot"] == 10025
        assert event["stop"] == 8 and event["target"] == 14 and event["interval_minutes"] == 5
        history = await client.get(path, params=dict(p, as_of_ms=slow - 1))
        assert history.json()["events"] == body["events"][:-1]
        assert (await client.get(path, params=dict(p, session="2026-12-29"))).status_code == 422
        assert (await client.post(path, params=p)).status_code == 405
    assert doc == await db[paper.COLLECTION].find_one({"_id": paper.identity(s)})
    await db[paper.COLLECTION].update_one(
        {"_id": paper.identity(s)}, {"$set": {"cuts.0.events.0.strike": 12000}}
    )
    with pytest.raises(MissingEvidence, match="INVALID_OBSERVATION"):
        await paper.load(db, s, slow)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "damage",
    [
        "missing",
        "late",
        "key",
        "end",
        "expiry",
        "wrong_bar",
        "off_tick",
        "option_gap",
        "warm_after_start",
        "late_worker",
    ],
)
async def test_reject_unsealed_or_wrong_inputs(database, damage):
    db, _ = database
    s = Session("NIFTY", DAY)
    terms = await seed(db, s)
    when = s.at(FIRST) + paper.WAKE
    if damage in ("missing", "late", "key", "end", "warm_after_start"):
        ts = s.at(OPEN if damage == "warm_after_start" else FIRST - 1)
        field = dict(
            missing={"bar_status": "partial"},
            late={"available_ms": s.at(FIRST) + GRACE_MS + 1},
            key={"instrument_key": "BSE_INDEX|SENSEX"},
            end={"bar_end_ms": s.at(FIRST - 1)},
            warm_after_start={"available_ms": s.at(FIRST - 1) + 1},
        )[damage]
        await db.candles_1m.update_one({"ts": ts}, {"$set": field})
    elif damage == "expiry":
        await db[BOOKS].update_one(
            {"_id": f"market-v1:{s.symbol}:{s.day}"}, {"$set": {"terms.0.expiry": "2026-12-31"}}
        )
    elif damage != "late_worker":
        field = "bars." + terms[0]["contract_key"]
        update = {
            "wrong_bar": {"$set": {field + ".key": terms[1]["contract_key"]}},
            "off_tick": {"$set": {field + ".close": 1001}},
            "option_gap": {"$unset": {field: 1}},
        }[damage]
        await db[BOOKS].update_one({"_id": market_inputs._key(s, FIRST)}, update)
    result = await paper.check(
        db, s, iter([when, when + 10000 if damage == "late_worker" else when]).__next__
    )
    assert result in {
        "SPOT_GAP",
        "INVALID_LISTING",
        "INVALID_RECEIPT_BAR",
        "INVALID_OPTION_MINUTE",
        "OPTION_GAP",
        "LATE",
    }
    assert not (await paper.load(db, s, when + 10000))["events"]


@pytest.mark.asyncio
async def test_warmup_is_causal(database, trials):
    db, _ = database
    s = Session("NIFTY", DAY)
    await seed(db, s)
    when = s.at(FIRST) + paper.WAKE
    await db.candles_1m.update_one({"ts": s.at(OPEN)}, {"$set": {"available_ms": s.at(558)}})
    assert await paper.check(db, s, lambda: when) == "OBSERVED"
    assert 0 not in trials[-1][1]
    (cut,) = (await db[paper.COLLECTION].find_one({}))["cuts"]
    assert cut["recovered_minutes"] == [556] and len(cut["inputs_hash"]) == 64
    assert cut["evidence_cutoff_ms"] == s.at(FIRST) + GRACE_MS < cut["observed_ms"] == when
    assert all(
        e["recovered_warmup"]
        and e["observation_only"]
        and e["evidence_cutoff_ms"] == cut["evidence_cutoff_ms"]
        for e in cut["events"]
    )


@pytest.mark.asyncio
async def test_worker_last_cut_uses_sealed_supplements_and_ttl(database, trials, monkeypatch):
    db, _ = database
    m = 870
    s = Session("SENSEX", DAY)
    terms = await seed(db, s, last=m)
    # No final chart candle. The existing shared I1 receipt independently proves the close.
    await db.candles_1m.delete_one({"ts": s.at(m - 1)})
    bar = dict(
        key=s.index_key,
        final=True,
        end_ms=s.at(m),
        received_ms=s.at(m) + 4000,
        open=1000000,
        low=1000000,
        high=1002500,
        close=1002500,
    )
    key = terms[1]["contract_key"]
    await db[BOOKS].update_one(
        {"_id": market_inputs._key(s, m)},
        {"$set": {"bars." + s.index_key: bar}, "$unset": {"bars." + key: 1}},
    )
    # One premium is available only in the sealed local WS lane.
    sealed = dict(
        bar,
        key=key,
        open=995,
        high=1005,
        low=990,
        close=1000,
        volume=50,
        source=market_inputs.WS_SOURCE,
        frame_ms=s.at(m) + 2000,
    )
    await db[BOOKS].insert_one(
        dict(
            _id=market_inputs._ws_key(s, m),
            symbol=s.symbol,
            session=s.day,
            expiry=terms[1]["expiry"],
            source=market_inputs.WS_SOURCE,
            master_ms=s.at(OPEN - 1),
            minute=m,
            sealed_ms=s.at(m) + 9000,
            bars={key: sealed},
        )
    )
    when = s.at(m) + paper.WAKE

    async def finish(target, clock, sleep):
        assert target == when + 60000
        monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "0")

    monkeypatch.setattr(paper, "now_ms", lambda: when)
    monkeypatch.setattr(paper, "_until", finish)
    await paper.run(db)
    indexes = await db[paper.COLLECTION].index_information()
    assert indexes["expires_at_1"]["expireAfterSeconds"] == 0
    doc = await db[paper.COLLECTION].find_one({"_id": paper.identity(s)})
    assert doc["last"] == m and doc["used"] == ["slow"]
    (event,) = doc["cuts"][0]["events"]
    assert not event["recovered_warmup"] and event["contract_key"] == key and event["spot"] == 10025
    assert trials[0][2][key][m]["volume"] == 50
    # An unavailable NIFTY catalogue did not interrupt SENSEX.
    other = await db[paper.COLLECTION].find_one({"symbol": "NIFTY"})
    assert other["checks"][0]["reason"] == "NO_MASTER" and not other.get("cuts")


@pytest.mark.asyncio
async def test_window_and_disable_before_io(monkeypatch):
    s = Session("NIFTY", DAY)
    for now in (
        s.at(574) + paper.WAKE,
        s.at(575) + paper.WAKE - 1,
        s.at(575) + paper.DEADLINE,
        s.at(871) + paper.WAKE,
    ):
        assert await paper.check(None, s, lambda: now) == "IDLE"
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "0")
    now = s.at(575) + paper.WAKE
    assert await paper.check(None, s, lambda: now) == "IDLE"
    assert (await paper.load(None, s, now))["status"] == "DISABLED"
