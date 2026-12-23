"""Local WS observations may tolerate small lags. Neither history nor strict policy changes."""

import pytest

from app.option_engine import local_fields, local_ws, live_view
from app.option_engine.config import OPEN, timing_grace
from app.option_engine.strategies.expiry import evaluate
from app.option_engine.terms import MissingEvidence
from tests import test_astra_local_matrix as matrix
from tests.test_astra_expiry import expiry_frames, NIFTY, SENSEX
from tests.test_astra_local_ws import enabled, tick, S, T, KEY, book
from tests.test_astra_shared_observer import database
from tests.test_option_engine_capture import isolated

FLAG = "ALPHAFORGE_ASTRA_TIMING_GRACE"


@pytest.mark.parametrize("field,boundary", [("oi", 245000), ("delta", 65000)])
def test_per_field_ages_and_immutable_timing_profile(field, boundary, enabled, monkeypatch):
    monkeypatch.delenv(FLAG, raising=False)
    old = local_ws.Tracker(S, book())
    assert not timing_grace()
    monkeypatch.setenv(FLAG, "1")
    current = local_ws.Tracker(S, book())
    for t in [old, current]:
        for at in [T - 100, T]:
            t.push(tick(at))
    assert not old.snapshot(T + boundary)[field]
    assert not current.snapshot(T + boundary + 1)[field]
    data = current.snapshot(T + boundary)
    assert data["summary"][field + "_grace"] == 1
    row = data[field][KEY]
    assert row["timing_policy"] == local_fields.GRACE
    monkeypatch.delenv(FLAG)
    # The recorded clock policy survives restart, independently of environment changes.
    assert local_fields.checked(S, KEY, field, row, T + boundary) == row
    with pytest.raises(MissingEvidence):
        local_fields.checked(S, KEY, field, row, T + boundary + 1)
    with pytest.raises(MissingEvidence):
        local_fields.checked(S, KEY, field, row, T - 1)
    with pytest.raises(MissingEvidence):
        local_fields.checked(S, KEY, field, dict(row, timing_policy="anything"), T)
    with pytest.raises(MissingEvidence):
        local_fields.checked(S, KEY, field, old.snapshot(T)[field][KEY], T + boundary)


@pytest.mark.parametrize(
    "lag,allowed", [(5000, True), (5001, True), (7000, True), (7001, False), (-1, False)]
)
def test_frame_lag_repeats_and_future_rejection(lag, allowed, enabled, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    t = local_ws.Tracker(S, book())
    for at in (T - 300, T):
        t.push(tick(at, received_ts=at - lag))
    sample = t.snapshot(T)
    assert bool(sample["oi"]) == allowed
    if allowed:
        assert sample["summary"]["oi_grace"] == int(lag > 5000)
        assert local_fields.checked(S, KEY, "oi", sample["oi"][KEY], T)
    t.gap()
    t.push(tick(T + 5))
    assert not t.snapshot(T + 5)["oi"]


@pytest.mark.parametrize("s", [NIFTY, SENSEX])
@pytest.mark.parametrize("side", ["CE", "PE"])
def test_delayed_s4_books_can_signal_only_in_local_observation(s, side):
    frames = expiry_frames(s, "S4", side)
    previous = {}
    for m, frame in frames.items():
        frame["timing_policy"] = local_fields.GRACE
        now = frame["received_ms"]
        frame["local_oi"] = {}
        for key, quote in frame["books"].items():
            quote["quote_ms"] = now - 2000
            quote["received_ms"] = now - 1200
            frame["local_oi"][key] = dict(
                contract_key=key,
                value=quote["oi"],
                field="oi",
                feed_continuous=True,
                timestamp_source=local_fields.MODE,
                connection="one",
                stream_connected_ms=s.at(OPEN),
                first_ms=now - 4000,
                seen_ms=quote["received_ms"],
                frame_ms=quote["quote_ms"],
                timing_policy=local_fields.GRACE,
            )
        if not previous:
            assert evaluate("S4", s, m, s.day, frame, {}, local=False)["reason"] == "STALE_BOOK"
            assert (
                evaluate("S4", s, m, s.day, dict(frame, timing_policy=None), {}, local=True)["reason"]
                == "STALE_BOOK"
            )
            too_old = {k: dict(q, quote_ms=now - 2001) for k, q in frame["books"].items()}
            assert (
                evaluate("S4", s, m, s.day, dict(frame, books=too_old), {}, local=True)["reason"]
                == "STALE_BOOK"
            )
            future = {k: dict(q, received_ms=now + 1) for k, q in frame["books"].items()}
            assert (
                evaluate("S4", s, m, s.day, dict(frame, books=future), {}, local=True)["reason"]
                == "STALE_BOOK"
            )
        previous = evaluate("S4", s, m, s.day, frame, previous, local=True)
    assert previous.get("candidate", {}).get("side") == side, previous["reason"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["S1", "S2", "S4"])
@pytest.mark.parametrize("s", [NIFTY, SENSEX])
async def test_real_journal_records_timing_for_replay(database, isolated, monkeypatch, tmp_path, s, name):
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    if name in ("S1", "S2"):
        original = local_ws.Tracker.push

        def delayed(self, row):
            # Same publication, just inside the local lag allowance. It cannot pass the old limit.
            at = row["ingest_ts"]
            original(self, dict(row, ts=at - 7000, received_ts=at - 6500))

        monkeypatch.setattr(local_ws.Tracker, "push", delayed)
    await matrix.test_independent_journals(database, isolated, monkeypatch, tmp_path, s, name, "PE", True)
    monkeypatch.delenv(FLAG)
    data = await live_view.load(database, s, s.at(900))
    (event,) = [e for e in data["events"] if e["kind"] == "signal"]
    assert event["details"]["timing_policy"] == local_fields.GRACE
    assert event["mode"] == local_fields.MODE
    if name in ("S1", "S2"):
        field = "delta" if name == "S1" else "oi"
        assert event["details"][field + "_lag_milliseconds"] == 6500
