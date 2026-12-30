"""Real strategy cuts and normalized feed ticks. Disposable evidence only."""
import json
from copy import deepcopy

import pytest

from app.option_engine import config, tick_watch, watch_rules
from app.option_engine.intrabar import Previews
from app.option_engine.strategies import directional, expiry
from tests.test_astra_directional import NIFTY, SENSEX, _frame, scenario
from tests.test_astra_expiry import expiry_frames
from tests.test_astra_tick_u import service, enable, matrix, isolated, s


def quote(token, p, t, **extra):
    return dict(dict(instrument_key=token, source="upstox_ws_v3", mode="full", initial_snapshot=False,
                     ts=t, received_ts=t+1, ingest_ts=t+2, stream_connection="connection",
                     stream_connected_ms=t - t % 86400000, last_price=p/100), **extra)


def pin(s, side="CE", m=564):
    token = s.study.segment + "|1234"
    term = dict(instrument_key=token, contract_key=token + "|" + s.day, expiry=s.day, side=side,
                used=False, above=False, strike=25000, base_paise=s.study.midpoint)
    return dict(last=m, through_ms=s.at(m)+10250, done=False, pins={side: term})


def ready(s):
    view = Previews()
    level, = watch_rules.pinned(s, pin(s))
    view.replace(s, "S5", "strict", [level], level.start)
    return view, level


@pytest.mark.parametrize("name", ["S1", "S2", "S3", "S4", "S6"])
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.asyncio
async def test_each_sealed_lane_can_preview_then_retract_before_confirmation(monkeypatch, s, name, side):
    owner, stream = service()
    monkeypatch.setattr(tick_watch, "_active", owner)
    if name in expiry.STOP:
        frames = list(expiry_frames(s, name, side).items())[:-1]
    elif name == "S2":
        f = _frame(name, s, s.day, side, 665)
        # Align the final closed future in the requested direction without a confirmed reclaim.
        last = f["bars"][f["future"]["contract_key"]][-1]
        last.update(close=last["open"] + (50 if side == "CE" else -50))
        frames = [(665, f)]
    else:
        frames = scenario(name, s, side=side)[:-1]
    state = {}
    for m, f in frames:
        state = (expiry if name in expiry.STOP else directional).evaluate(name, s, m, s.day, f, state)
    assert not state.get("candidate")
    t = s.at(m) + 11250
    monkeypatch.setattr(tick_watch, "now_ms", lambda: t)
    packet = dict(minute=m, expiry=s.day, decision_ms=t, inputs={name: f})
    await tick_watch.sealed(None, s, packet, dict(signals=[]), {name: state}, False)
    target = [v for v in owner.preview.levels.values() if v.event["side"] == side]
    assert target, state["reason"]
    if name == "S2":
        assert len(target) == 2
    level = target[0]
    if level.other:
        other_price = sum(level.spot_range)//2 if level.spot_range else level.ceiling - 5
        stream._broadcast([quote(level.other, other_price, t+5)])
    stream._broadcast([quote(level.token, level.minimum, t+10)])
    owner.drain(t+12)
    event, = owner.preview.snapshot(s, t+12)
    assert event["kind"] == "watch" and event["side"] == side and event["strategy"] == name
    assert event["contract_key"] == level.token + "|" + s.day and event["signal_id"] is None
    assert event["observation_only"] and not owner.tracks and not owner.preview.snapshot(s, t+11)
    stream._broadcast([quote(level.token, level.minimum-level.tick, t+20)])
    owner.drain(t+22)
    lost, = owner.preview.snapshot(s, t+22)
    assert lost["kind"] == "invalidated" and lost["reason"] == "PREMIUM_LOST_TRIGGER"
    assert not owner.tracks


@pytest.mark.asyncio
@pytest.mark.parametrize("side", ["CE", "PE"])
async def test_s5_real_journal_watch_precedes_first_signal_and_never_commits(s, side, monkeypatch, isolated):
    enable(monkeypatch)
    tape = await matrix._s5(monkeypatch, s, side, False)
    owner, stream = service(tape)
    monkeypatch.setattr(tick_watch, "_active", owner)
    monkeypatch.setattr(tick_watch, "now_ms", tape.clock)
    for m in range(config.REFERENCE, config.FIRST_SIGNAL):
        assert await tape.collect(m) and await tape.decide(m)
    frozen = deepcopy(tape.journal.doc)
    level, = [l for l in owner.preview.levels.values() if l.event["side"] == side]
    assert level.minimum == (3*frozen["state"]["pins"][side]["base_paise"] + 1)//2
    t = tape.clock()
    stream._broadcast([quote(level.token, px, t+i) for i, px in
                       enumerate((level.minimum-5, level.minimum, level.minimum+5), 1)])
    tape.now += 10
    owner.drain(tape.now)
    assert owner.preview.generation == 1
    body = tick_watch.messages(tape, s)
    payload = json.loads((await anext(body)).removeprefix("data: "))
    await body.aclose()
    assert payload["watch_events"][0]["kind"] == "watch" and not payload["tick_updates"]
    assert tick_watch.preview_view(tape, s, tape.now)["watch_events"] == payload["watch_events"]
    assert not tick_watch.preview_view(tape, s, t)["watch_events"]
    stream._broadcast([quote(level.token, level.minimum-5, t+15), quote(level.token, level.minimum, t+16)])
    owner.drain(t+25)
    assert owner.preview.generation == 3 and tape.journal.doc == frozen and not tape.signals
    assert await tape.collect(config.FIRST_SIGNAL) and await tape.decide(config.FIRST_SIGNAL)
    assert len(tape.signals) == 1 and tape.signals[0]["side"] == side
    assert not owner.preview.snapshot(s, tape.now)


@pytest.mark.parametrize("damage", [dict(initial_snapshot=True), dict(inferred_clock=True), dict(side="PE"),
                                   dict(source="rest"), dict(expiry="2027-01-01"), dict(last_price=True),
                                   dict(mode="ltpc"), dict(stream_connection=""), dict(strike=100)])
def test_reject_unscoped_or_stale_ticks(s, damage):
    v, l = ready(s)
    t = l.start + 1
    v.accept(quote(l.token, l.minimum, t, **damage), t+2)
    v.accept(quote(l.token, l.minimum, t), t+5001)
    v.accept(quote(l.token, l.minimum, t), t+1)
    v.accept(quote(l.token, l.minimum, l.start-1), t+2)
    v.accept(quote(l.token, l.minimum, l.end), l.end+2)
    assert not v.events


def test_gap_stale_out_of_order_and_reconnection_do_not_reuse_a_trade(s):
    v, l = ready(s)
    t = l.start + 30
    v.accept(quote(l.token, l.minimum, t), t+2)
    v.accept(quote(l.token, l.minimum-1, t-1), t+3)
    assert v.snapshot(s, t+3)[0]["kind"] == "watch"
    assert not v.snapshot(SENSEX if s == NIFTY else NIFTY, t+3)
    v.check(t+5001)
    assert v.snapshot(s, t+5001)[0]["reason"] == "QUOTE_GAP"
    v.accept(quote(l.token, l.minimum, t+5010), t+5012)
    v.gap(t+5013)
    v.accept(quote(l.token, l.minimum, t+5010), t+5014)
    assert v.snapshot(s, t+5014)[0]["kind"] == "invalidated"
    v.check(l.end+20000)
    assert not v.tokens()


def test_no_s5_preview_without_eligible_sealed_reset(s):
    for m in (563,839):
        assert not list(watch_rules.pinned(s, pin(s, m=m)))
    for k in ("used", "above"):
        state = pin(s)
        state["pins"]["CE"][k] = True
        assert not list(watch_rules.pinned(s, state))


def test_sensex_clock_lead_is_bounded_and_preview_only(s):
    v, l = ready(s)
    t = l.start + 100
    v.accept(quote(l.token, l.minimum, t, ts=t+1002), t+2)
    assert not v.events
    v.accept(quote(l.token, l.minimum, t, ts=t+804), t+2)
    if s.symbol == "SENSEX":
        assert v.snapshot(s, t+2)[0]["decision_ms"] == t+2
        v.accept(quote(l.token, l.minimum-5, t+100, ts=t+830), t+102)
        assert v.snapshot(s, t+102)[0]["kind"] == "invalidated"
    else:
        assert not v.events


def test_new_bar_cannot_keep_previous_preview_alive_or_fabricate_confirmation(s):
    v, l = ready(s)
    v.accept(quote(l.token, l.minimum, l.end-100), l.end-98)
    assert v.snapshot(s, l.end-1)
    assert not v.snapshot(s, l.end)
    v.accept(quote(l.token, l.minimum-10, l.end+100), l.end+102)
    assert not v.snapshot(s, l.end+102)
    v.replace(s, "S5", "strict", [], l.end+10250, {"CE"})
    assert not v.events
