"""Phase J synthetic acceptance matrix. Real Mongo queries, no live market or account."""

import json
from datetime import date, timedelta

import pytest

from app.nse_calendar import trading_days_in_range
from app.option_engine import field_clocks, manifest, market, observer
from app.option_engine.config import (
    COLLECTION,
    FIRST_SIGNAL,
    FLAG,
    GRACE_MS,
    MINUTE,
    OPEN,
    REFERENCE,
    SHARED_FLAG,
    SHARED_JOURNAL,
    Session,
)
from app.option_engine.observation_store import report
from app.option_engine.policy import ARMS
from app.session_spec import OPTIONS, session_spec
from tests.test_astra_directional import NIFTY, SENSEX, _series, scenario
from tests.test_astra_directional_data import _cut as directional_cut
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_expiry_data import _cut as expiry_cut
from tests.test_astra_shared_observer import database
from tests.test_option_engine_capture import isolated, provider

# Deliberately break one required input for the third run of each case.
REASONS = {
    "S1": ("EXPANSION_SETUP", "MISSING_TIMED_DELTA"),
    "S2": ("SQUEEZE_SETUP", "MISSING_PRIOR_OI"),
    "S3": ("VOLUME_CLOSE", "INCOMPLETE_OPTION_MINUTE"),
    "S4": ("VOLUME_SURGE", "UNVERIFIED_OI"),
    "S5": ("CLOSE_AT_OR_ABOVE_150_PERCENT", "MISSING_TOKEN"),
    "S6": ("FAILED_BREAK_SETUP", "MISSING_MEMBER_PREFIX"),
}


def _bar(row):
    return dict(
        ts=row["end_ms"] - MINUTE,
        volume=row.get("volume", 0),
        **{k: row[k] / 100 for k in ("open", "high", "low", "close")},
    )


async def _seed(db, s, cut, spot, options):
    """Preload the entire tape, including future minutes, before the first observation."""
    await db.candles_1m.insert_many(
        [dict(_bar(r), instrument=s.symbol, bar_status="final", available_ms=r["received_ms"]) for r in spot]
    )
    terms = {t["contract_key"]: t for t in cut.terms}
    await db.options_1m.insert_many(
        [
            dict(
                _bar(row),
                **terms[key],
                underlying=s.symbol,
                expiry_date=s.day,
                last_retrieved_at=row["received_ms"],
                bar_end_ts=row["end_ms"],
            )
            for key, rows in options.items()
            for row in rows
        ]
    )
    book = dict(
        symbol=s.symbol,
        session=s.day,
        expiry=s.day,
        known_ms=cut.master_ms,
        terms=cut.terms,
        future=getattr(cut, "context", {}).get("future"),
    )
    await db[market.BOOKS].insert_one(dict(book, _id=f"market-v1:{s.symbol}:{s.day}"))
    return book


async def _fields(db, s, monkeypatch, end, terms, values):
    # Exercise the optional feed with an explicit update time and a later local arrival.
    monkeypatch.setenv(field_clocks.SOURCE, "fixture")
    monkeypatch.setattr(field_clocks, "_now", lambda: end + 1000)
    packet = dict(
        schema=field_clocks.SCHEMA,
        source="fixture",
        symbol=s.symbol,
        session=s.day,
        expiry=s.day,
        end_ms=end,
        legs=[
            dict(
                contract_key=t["contract_key"],
                side=t["side"],
                strike_paise=t["strike"] * 100,
                **values[t["contract_key"]],
            )
            for t in terms
            if t["contract_key"] in values
        ],
    )
    assert await field_clocks.record(db, s, packet) == "FIELDS_RECORDED"


def _cycle(s, cut, options):
    # Give S2 a complete synthetic prior weekly history, dated to this same contract.
    prior = date.fromisoformat(s.day) - timedelta(days=7)
    days = trading_days_in_range((prior + timedelta(days=1)).isoformat(), s.day)
    keys = [t["contract_key"] for t in cut.terms[:6]]  # ATM and both adjacent strikes
    for day in days[:-1]:
        close = session_spec(day, OPTIONS, index_expiry=s.day).close_min
        for key in keys:
            options[key].extend(_series(Session(s.symbol, day), key, close, 10000))
    return dict(previous_expiry=prior.isoformat(), keys=keys)


async def _directional(db, s, name, side, bad, monkeypatch, tmp_path):
    tape = scenario(name, s, s.day, side)
    cuts = [directional_cut(s, m, frame) for m, frame in tape]
    cut = cuts[-1]
    chains = [c.chain.return_value for c in cuts]
    support = cut.db.candles_1m.rows
    options = cut.option_bars.return_value
    scope = dict(schema=manifest.SCHEMA, symbol=s.symbol, session=s.day, expiry=s.day)
    source = dict(source="fixture", version="v1", published_ms=s.at(OPEN - 10))
    for row in support:
        row["volume_mode"] = "minute_delta"
    if name == "S2":
        scope["cycle"] = dict(source, **_cycle(s, cut, options))
        prior = cut.db.chain_snapshots.find_one.return_value
        if bad:
            prior["received_at_ms"] = prior["captured_at_ms"] + GRACE_MS + 1
        chains.append(prior)
    elif bad and name == "S1":
        for pair in chains[-1]["strikes"]:
            for leg in ("ce", "pe"):
                pair[leg]["delta_ms"] -= MINUTE + 1
    elif name == "S6":
        mapping = {
            key: f"{s.study.segment[:3]}_EQ|INE000A0100{i}"
            for i, key in enumerate(cut.context["basket"]["keys"])
        }
        scope["basket"] = dict(
            source, keys=list(mapping.values()), weights_bps=[955, 812, 743, 631, 505], adjusted=True
        )
        for row in support:
            if row["instrument"] in mapping:
                row["instrument"] = mapping[row["instrument"]]
        if bad:
            support.pop()  # Remove one member's last minute after arming.
    book = await _seed(db, s, cut, cut.spot_bars.return_value, options)
    if name in ("S2", "S6"):
        monkeypatch.setenv(manifest.DIRECTORY, str(tmp_path))
        (tmp_path / f"{s.symbol}-{s.day}.json").write_text(json.dumps(scope), encoding="utf8")
        status = await manifest.prepare(db, s, book, lambda: s.at(OPEN))
        assert status["basket" if name == "S6" else "cycle"] == "ACCEPTED"
    if side == "PE" and name in ("S1", "S2"):
        # No native field clocks. Only the supplemental records can unlock these signals.
        for chain in sorted(chains, key=lambda c: c["captured_at_ms"]):
            values = {}
            for pair in chain["strikes"]:
                for key in ("ce", "pe"):
                    leg = pair[key]
                    values[leg["instrument_key"] + "|" + s.day] = (
                        dict(delta_bps=round(leg["delta"] * 10000), delta_ms=leg.pop("delta_ms"))
                        if name == "S1"
                        else dict(oi=leg["oi"], oi_updated_ms=leg.pop("oi_updated_ms"))
                    )
            await _fields(db, s, monkeypatch, chain["captured_at_ms"], book["terms"], values)
    await db.ticks.insert_one(cut.db.ticks.find_one.return_value)
    await db.chain_snapshots.insert_many(chains)
    await db.candles_1m.insert_many(support)
    return book, min(cuts[0].minute, cut.minute - 1), cut.minute


async def _expiry(db, s, name, side, bad, monkeypatch):
    tape = expiry_frames(s, name, side)
    ticks, options = {}, {}
    for m, frame in tape.items():
        cut = expiry_cut(s, m, frame, timed_oi=not (name == "S4" and (bad or side == "PE")))
        if m == min(tape):
            spot = cut.spot_bars.return_value
        for row in cut.db.ticks.rows:
            ticks[row["instrument_key"], row["ingest_ts"]] = row  # One 13:55 VIX anchor.
        for key, rows in cut.option_bars.return_value.items():
            if bad and name == "S3" and m == max(tape):
                rows[0]["received_ms"] = s.at(m) + GRACE_MS + 1
            options.setdefault(key, []).extend(rows)
    await db.ticks.insert_many(list(ticks.values()))
    book = await _seed(db, s, cut, spot, options)
    if name == "S4" and side == "PE":
        for m, frame in tape.items():
            values = {k: dict(oi=quote["oi"], oi_updated_ms=s.at(m)) for k, quote in frame["books"].items()}
            await _fields(db, s, monkeypatch, s.at(m), book["terms"], values)
    return book, min(tape), max(tape)


async def _s5(monkeypatch, s, side, bad):
    tape = provider(monkeypatch, s)
    assert await tape.collect()
    tokens = {r["instrument_key"] for r in tape.book if r["instrument_type"] == side}

    def premium(market, data):
        if bad:
            data.pop("0")
        else:
            for item in data.values():
                if item["instrument_token"] not in tokens:
                    item["prev_ohlc"].update(dict.fromkeys(("open", "high", "low", "close"), market.base))

    tape.fault = premium
    return tape


@pytest.mark.asyncio
@pytest.mark.parametrize("s", [NIFTY, SENSEX], ids=["NIFTY", "SENSEX"])
@pytest.mark.parametrize("name", ARMS)
@pytest.mark.parametrize("case", ["CE", "PE", "rejected"])
async def test_observation_matrix(database, monkeypatch, isolated, tmp_path, s, name, case):
    db = database
    monkeypatch.setenv(SHARED_FLAG, "1")
    monkeypatch.setenv(FLAG, "1" if name == "S5" else "0")
    monkeypatch.delenv(field_clocks.SOURCE, raising=False)
    bad = case == "rejected"
    side = "CE" if bad else case
    if name == "S5":
        tape = await _s5(monkeypatch, s, side, bad)
        book, first, last = None, REFERENCE, REFERENCE if bad else FIRST_SIGNAL
    elif name in ("S3", "S4"):
        book, first, last = await _expiry(db, s, name, side, bad, monkeypatch)
    else:
        book, first, last = await _directional(db, s, name, side, bad, monkeypatch, tmp_path)

    saved = []
    for minute in range(first, last + 1):
        if name == "S5":
            assert await tape.collect(minute) and await tape.decide(minute)
            await db[COLLECTION].replace_one({"_id": s.key}, tape.journal.doc, upsert=True)
        when = s.at(minute) + observer._wake(minute)
        # Each call reconstructs state from the persisted checkpoint.
        assert await observer.observe_once(db, s, book, lambda: when)
        assert not await observer.observe_once(db, s, book, lambda: when)
        if minute in (first, last - 1, last):
            doc = await db[SHARED_JOURNAL].find_one({"_id": observer.identity(s)})
            saved.append(report(s, doc, when))

    assert len(doc["steps"]) == last - first + 1
    for prefix in saved:
        assert report(s, doc, prefix["through_ms"], verify=True) == prefix
    assert not report(s, doc, when - 1, verify=True)["signals"]
    result = saved[-1]
    status = result["strategies"][name]
    assert status["reason"] == REASONS[name][bad], status
    if bad:
        assert not result["signals"]
        return

    assert result["expiry"] == s.day
    (signal,) = result["signals"]
    assert signal["strategy"] == name and signal["side"] == side
    if name == "S5":
        (event,) = tape.signals
        assert signal["signal_id"] == event["id"] == f"{s.key}:{last}:{side}:signal"
        assert signal["decision_ms"] == event["decision_ms"] == s.at(last) + GRACE_MS
        key = event["evidence"]["contract_key"]
    else:
        assert signal["signal_id"] == f"{observer.identity(s)}:{last}:{name}:{side}"
        assert signal["decision_ms"] == when
        pair = book["terms"][2:4] if name in ("S3", "S4") else book["terms"][:2]
        (key,) = [t["contract_key"] for t in pair if t["side"] == side]
    assert signal == status
    assert signal["contract_key"] == key and key.endswith("|" + s.day)
