"""Session evidence must match the registered local call and both marker clocks."""

import json

import pytest

from app.option_engine.config import Session
from app.option_engine.observation_store import digest
from tools.astra_forward_checkpoint import DAY, RULE, VERSION, chart_status, summarize


@pytest.mark.parametrize("symbol", RULE)
def test_compare_the_original_observation_to_actual_draws(symbol, tmp_path):
    s = Session(symbol, DAY)
    minute = 580
    end = s.at(minute)
    seen = end + 11_000
    token = s.study.segment + "|321"
    expiry = "2026-12-29" if symbol == "NIFTY" else "2026-12-31"
    event = dict(
        id=f"{VERSION}:{symbol}:{DAY}:{RULE[symbol]}",
        symbol=symbol,
        session=DAY,
        interval_minutes=5,
        rule_id=RULE[symbol],
        decision_ms=seen,
        valid_until_ms=seen + 60_000,
        evidence_cutoff_ms=end + 10_000,
        recovered_warmup=False,
        observation_only=True,
        instrument_key=token,
        expiry=expiry,
        contract_key=token + "|" + expiry,
        side="CE",
        strike=25200,
    )
    cut = dict(
        minute=minute, events=[event], reason="OBSERVED", evidence_cutoff_ms=end + 10_000, observed_ms=seen
    )
    cut["digest"] = digest(cut)
    now = end + 600_000
    batch = dict(
        symbol=symbol,
        session=DAY,
        status="ENABLED",
        observation_only=True,
        rules=[dict(id=RULE[symbol], symbols=[symbol], interval_minutes=5)],
        events=[event],
        as_of_ms=now,
    )
    result = summarize(s, now, batch, {"cuts": [cut]})
    assert result["state"] == "OBSERVED" and result["missing_ist"] == ["09:35"]
    assert result["expected"] == 2
    index = dict(
        time=end // 1000 - 60, draw_ms=seen + 7000, clicked=True, price_match=True, label="TEST BUY CE"
    )
    option = dict(index, draw_ms=seen + 61000, label="TEST BUY CE · past")
    check = dict(
        asset="/static/js/main.5e34be69.js",
        ok=True,
        timeframe="1m",
        event_id=event["id"],
        index=index,
        option=option,
    )
    row = dict(
        session=DAY,
        symbol=symbol,
        revision="demo",
        at_ms=now,
        state="BOTH_PAST_OR_MIXED",
        event_id=event["id"],
        decision_ms=seen,
        contract_key=event["contract_key"],
        checked=check,
    )

    def visual(**changes):
        (tmp_path / "forward.ndjson").write_text(json.dumps(dict(row, **changes)) + "\n{", encoding="utf-8")
        status = chart_status(tmp_path, {"git_revision": "demo"}, {symbol: result})
        assert status["unreadable"] == 1
        return result["events"][0]["paired_chart"]

    assert visual() == {"index": "FRESH", "option": "PAST"}
    for changes in [{"revision": "other"}, {"contract_key": "other"}, {"decision_ms": seen + 1}]:
        assert set(visual(**changes).values()) == {"UNVERIFIED"}
    assert visual(checked=dict(check, option=dict(option, price_match=False)))["option"] == "PRICE_MISMATCH"
    cut["reason"] = "NO_SETUP"
    assert summarize(s, now, batch, {"cuts": [cut]})["state"] == "EVIDENCE_MISMATCH"


def test_missing_data_is_never_a_quiet_session():
    s = Session("NIFTY", DAY)
    now = s.at(945)
    batch = dict(
        symbol=s.symbol,
        session=DAY,
        status="ENABLED",
        observation_only=True,
        rules=[dict(id=RULE[s.symbol], symbols=[s.symbol], interval_minutes=5)],
        events=[],
        as_of_ms=now,
    )
    r = summarize(s, now, batch, None)
    assert r["state"] == "NO_CHECKS" and r["expected"] == len(r["missing_ist"]) == 60
