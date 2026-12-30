"""Pure checks for exact, recorded ASTRA replay and optional retained-price diagnostics."""
import pytest

from scripts import astra_history_recorded as recorded

S = recorded.Session("SENSEX", "2026-12-24")


def sample(minute, reason, *, clock=None, name="S4"):
    when = S.at(minute) + 20000
    status = dict(decision_ms=clock or when, reason=reason)
    return dict(result=dict(minute=minute, decision_ms=when, strategies={name: status}))


def test_real_receipts_and_cascades_remain_distinct():
    steps = [sample(840, "RANGE_VETO"), sample(841, "EXPIRY_SEQUENCE_GAP"),
             sample(842, "EXPIRY_SEQUENCE_GAP"), sample(843, "NO_EXPANSION", name="S1"),
             sample(844, "NO_EXPANSION", name="S1", clock=S.at(843)+20000)]
    causes = recorded.causes(steps)
    assert causes["S4"]["first"] == dict(at="14:00", reason="RANGE_VETO")
    assert causes["S4"]["sequence_gaps"] == 2
    assert causes["S4"]["checks"] == 3
    assert causes["S1"]["reasons"] == {"NO_EXPANSION": 1}


def test_missing_minutes_not_counted_as_no_setup():
    slots = recorded.minutes([562, 563, 565], 560, 566)
    assert slots["missing"] == ["09:20", "09:21", "09:24"]
    assert slots["recorded"] == 3
    with pytest.raises(recorded.MissingEvidence, match="INVALID_MINUTE_SET"):
        recorded.minutes([562, 562], 560, 566)


def test_earliest_corroboration_needs_both_journals_in_the_actual_minute():
    event = dict(decision_ms=S.at(586)+10000)
    strict = dict(steps=[sample(586, "WATCHING")])
    local = dict(steps=[sample(586, "AWAITING_5M")])
    local["steps"][0]["result"]["decision_ms"] += 12
    assert recorded.corroboration(event, strict, local) == S.at(586) + 20012
    assert recorded.corroboration(event, strict, None) is None
    assert recorded.corroboration(event, strict, dict(steps=[sample(587, "WATCHING")])) is None


def test_deep_replay_checks_final_state_and_rejects_future_tail():
    packet = dict(minute=840, decision_ms=S.at(840)+20000, expiry=S.day,
                  inputs={name: "WINDOW_BLOCKED" for name in recorded.ARMS})
    state, step, blocks = recorded.observation_store._transition(S, {}, packet)
    doc = dict(_id=recorded.observer.identity(S), version=recorded.observer.VERSION, steps=[step],
               blocks=blocks, state=state, checkpoint=recorded.observation_store.digest(state))
    assert recorded.verify_lane(S, doc, False)["status"] == "VERIFIED"
    with pytest.raises(recorded.MissingEvidence, match="CHECKPOINT_DIVERGED"):
        recorded.verify_lane(S, dict(doc, state={}), False)
    step["result"]["decision_ms"] = S.at(1440)
    with pytest.raises(recorded.MissingEvidence, match="OUT_OF_SESSION_RECEIPT"):
        recorded.verify_lane(S, doc, False)


CLOCK = S.at(629)+20000
TERM = dict(instrument_key="BSE_FO|1234", contract_key="BSE_FO|1234|2026-12-24",
            side="PE", expiry=S.day, strike=82500, tick_paise=5)


def tick(offset, ask=96.50, **more):
    t = CLOCK + offset
    row = dict(instrument_key=TERM["instrument_key"], source="upstox_ws_v3", mode="full",
               stream_connection="ws", ts=t-10, ingest_ts=t+20, received_ts=t, initial_snapshot=False,
               best_bid_price=96.25, best_ask_price=ask, best_bid_quantity=100, best_ask_quantity=125)
    return dict(row, **more)


@pytest.mark.parametrize("extra,reason", [
    ([tick(240), tick(2981)], "NO_DELAYED_BOOK"),
    ([tick(250, 96.60)], "PRICE_WITHIN_LIMIT"),
    ([tick(250, 96.65)], "ABOVE_LIMIT"),
    ([tick(500, 96.50), tick(500, 96.55)], "NO_DELAYED_BOOK"),
    ([tick(250, expiry_date="2026-12-31")], "NO_DELAYED_BOOK"),
    ([tick(250, initial_snapshot=True)], "NO_DELAYED_BOOK"),
    ([tick(250, mode="ltpc")], "NO_DELAYED_BOOK"),
])
def test_observed_price_limits_and_clock_boundaries(extra, reason):
    record = recorded.quote_check([tick(-100), *extra], TERM, CLOCK)
    assert record["reason"] == reason
    assert record["limit_paise"] == 9665


def test_no_lookahead_at_decision():
    result = recorded.quote_check([tick(400)], TERM, CLOCK)
    assert result["reason"] == "NO_DECISION_BOOK"
    assert result["limit_paise"] is None
    assert result["first_delayed_ask_paise"] == 9650
