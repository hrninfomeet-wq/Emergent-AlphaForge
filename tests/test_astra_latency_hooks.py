"""Production clocks come from new transitions, never a replay or a chart poll."""
from unittest.mock import AsyncMock, Mock

import pytest
from pymongo.errors import DuplicateKeyError

from app.option_engine import config, journal, latency, observer, s3_minute, s3_shadow, shadow_view
from app.option_engine.minute_price import Early
from tests.test_astra_intrabar import quote, ready
from tests.test_astra_minute_price import bar, seed
from tests.test_astra_s3_minute import seed as seed_early
from tests.test_astra_s3_shadow_mongo import _seed, database

S = config.Session("NIFTY", "2026-12-29")


@pytest.mark.asyncio
@pytest.mark.parametrize("local", [False, True])
async def test_each_quiet_lane_once_on_ack_including_without_chart_watch(monkeypatch, local):
    m = 660
    t = S.at(m)+observer._wake(m)
    monkeypatch.setenv(config.SHARED_FLAG, "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LOCAL_WS", "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_LIVE_VIEW", "1")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_CHART_WATCH", "0")
    monkeypatch.setenv("ALPHAFORGE_ASTRA_SHADOW", "0")
    inputs = {k: "MISSING_EVIDENCE" for k in observer.ARMS}
    monkeypatch.setattr(observer, "collect", AsyncMock(return_value=(S.day, inputs)))
    hook = Mock()
    monkeypatch.setattr(latency, "commit", hook)
    table = AsyncMock()
    table.find_one.return_value = None
    db = {config.SHARED_JOURNAL: table}
    table.insert_one.side_effect = lambda *_: hook.assert_not_called()
    assert await observer._observe(db,S,None,lambda:t,t,m,local=local)
    hook.assert_called_once_with(S, "local" if local else "strict", m, t, [])
    table.insert_one.side_effect = DuplicateKeyError("other owner")
    assert not await observer._observe(db,S,None,lambda:t,t,m,local=local)
    hook.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("visible", [True, False])
async def test_s5_skip_does_not_inflate_marker_count(monkeypatch, visible):
    m = 565
    packet = dict(minute=m, decision_ms=S.at(m)+config.GRACE_MS)
    rows = [dict(kind="skip",id="gap")]
    if visible:
        rows.append(dict(kind="signal",id="ce"))
    monkeypatch.setattr(journal, "reduce_step", lambda *_: ({}, rows, None))
    monkeypatch.setattr(journal, "tick_watch_enabled", lambda: False)
    hook = Mock()
    monkeypatch.setattr(latency, "commit", hook)
    table = AsyncMock()
    db = {config.COLLECTION:table}
    table.insert_one.side_effect = lambda *_: hook.assert_not_called()
    assert await journal.append(db,S,None,packet)
    hook.assert_called_once_with(S,"s5",m,packet["decision_ms"],rows[1:])
    table.insert_one.side_effect = DuplicateKeyError("other owner")
    assert not await journal.append(db,S,None,packet)
    hook.assert_called_once()


def test_each_tick_transition_uses_current_feed_clocks_only(monkeypatch):
    hook = Mock()
    monkeypatch.setattr(latency,"produced",hook)
    view, level = ready(S)
    t = level.start+1
    for i, delta in enumerate((0,5,-5,-5,0)):
        view.accept(quote(level.token,level.minimum+delta,t+10*i),t+10*i+5)
    view.gap(t+80)
    view.gap(t+81)
    assert len(view.snapshot(S,t+82)) == 1
    calls = hook.call_args_list
    assert [c.args[0]["kind"] for c in calls] == ["watch","invalidated","watch","invalidated"]
    for c, at in zip(calls, (t,t+20,t+40,None)):
        assert c.kwargs == dict(feed_ms=at+1 if at else None, received_ms=at+2 if at else None)
    assert calls[-1].args[0]["reason"] == "QUOTE_GAP"
    assert calls[1].args[0]["id"] == calls[0].args[0]["id"]+":invalidated"


def test_early_uses_last_required_input_and_does_not_reuse_it_on_gap(monkeypatch):
    hook = Mock()
    monkeypatch.setattr(latency,"produced",hook)
    level, data = seed(S,"S1","CE")
    key = (S.symbol,S.day,"S1","strict","CE",level.token)
    m = 661
    bars = {k:[bar(S,m,k,v)] for k,v in data.items()}
    bars[level.other+"|"+S.day][0].update(received_ms=S.at(m)+4000,frame_ms=S.at(m)+3000)
    obs = Early()
    regime = dict(state="UNKNOWN",efficiency_pct=None)
    assert obs.evaluate(S,m,key,level,bars,S.at(m)+4500,regime,False)
    assert not obs.evaluate(S,m+1,key,level,{},S.at(m+1)+4500,regime,False)
    assert obs.evaluate(S,m+1,key,level,{},S.at(m+1)+10500,regime,True)
    first, last = hook.call_args_list
    assert first.args[0]["kind"] == "early"
    assert first.kwargs == dict(feed_ms=S.at(m)+3000,received_ms=S.at(m)+4000)
    assert last.args[0]["reason"] == "EARLY_DATA_GAP"
    assert last.kwargs == dict(feed_ms=None,received_ms=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("early", [True,False])
async def test_shadow_ack_once_with_chart_id_and_recorded_book(database,monkeypatch,early):
    db,restart = database
    hook = Mock()
    monkeypatch.setattr(latency,"produced",hook)
    m = 661 if early else 660
    cut = S.at(m)+config.GRACE_MS
    now = S.at(m)+(s3_minute.WAKE if early else s3_shadow.WAKE)
    monkeypatch.setattr(s3_shadow,"now_ms",lambda:now)
    if early:
        await seed_early(db,S,"CE",m)
        assert await s3_minute.check(db,S,lambda:now) == "EARLY_SHADOW"
        await s3_minute.check(restart,S,lambda:now)
        event, = await s3_minute.events(restart,S,now)
    else:
        await _seed(db,S,"CE",65)
        assert await s3_shadow.checkpoint(db,S,now) == "SCANNING"
        await s3_shadow.checkpoint(restart,S,now+60000)
        event, = await shadow_view.events(restart,S,now)
    hook.assert_called_once_with(event,feed_ms=cut-200,received_ms=cut-100)
