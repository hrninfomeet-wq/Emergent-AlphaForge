from datetime import date, timedelta

import pytest

from app.option_engine.config import Session
from app.option_engine.terms import MissingEvidence
from scripts import astra_s3_adaptation as study

S = Session("NIFTY", "2026-12-22")
M = 660


def bars(steps):
    closes = [10000]
    for delta in steps:
        closes.extend([closes[-1]+delta]*5)
    return [study.bar(S, M-45+i, S.index_key, (c, c, c, c)) for i,c in enumerate(closes)]


@pytest.mark.parametrize("moves,ce,pe", [
    ([1]*6, True, False), ([-1]*6, False, True), ([1,-1]*3, False, False),
    ([0]*6, False, False), ([10]+[0]*5, False, False), ([1,-3]*3, False, True),
])
def test_pre_setup_condition(moves, ce, pe):
    assert study.direction(S, M, "CE", bars(moves)) is ce
    assert study.direction(S, M, "PE", bars(moves)) is pe


@pytest.mark.parametrize("fault", ["missing", "future", "late", "other", "forming", "wrong_key"])
def test_prior_clock(fault):
    rows = bars([1]*6)
    if fault == "missing":
        del rows[6]
    elif fault == "future":
        rows[-1]["end_ms"] = S.at(M)
    elif fault == "late":
        rows[-1]["received_ms"] += 10001
    elif fault == "other":
        rows[15] = rows[14]
    elif fault == "forming":
        rows[0]["final"] = False
    else:
        rows[4]["key"] = "bad"
    with pytest.raises(MissingEvidence):
        study.direction(S, M, "CE", rows)


def setup(i, net=1, symbol="NIFTY"):
    return dict(day=(date(2025, 1, 1)+timedelta(days=i)).isoformat(), symbol=symbol,
                net_stress=net, tick_paise=5, lot_size=65, entry=1000, state="PRICED")


def test_rolling_counts_days_before_today_and_observes_skips():
    tape = [setup(i) for i in range(26)]
    rows = list(study.walk_forward(tape + [setup(26, -100), setup(26, 0, "SENSEX"), setup(27)]))
    assert all(not allow and not ready for _, allow, ready in rows[:26])
    assert all(allow and ready for _, allow, ready in rows[26:28])
    assert not rows[-1][1] and rows[-1][2]
    revised = list(study.walk_forward(tape + [setup(26, 1000), setup(26, 50, "SENSEX")]))
    assert [row[1:] for row in revised] == [row[1:] for row in rows[:28]]


def test_rolling_discards_outlier_and_forgets_old_loss():
    assert not study.rolling([1]*25)
    assert not study.rolling([0]*25+[10000])
    assert study.rolling([-10000]+[1]*26)
    assert not study.rolling([1]*24+[-24,10000])


@pytest.mark.parametrize("rows", [[setup(2),setup(1)], [setup(1),setup(1)],
                                   [dict(setup(0), state="PATH_GAP")]])
def test_no_ambiguous_or_unpriced_feedback(rows):
    with pytest.raises(MissingEvidence):
        list(study.walk_forward(rows))


def test_one_cluster_preserves_paired_returns_and_skips():
    rows = [dict(setup(0), net=-200, direction=False), dict(setup(1), net=100, direction=True)]
    bands = study.weekly_intervals(rows, "direction", 50)
    assert bands == {"weeks": 1, "vs_cash": [50, 50], "vs_baseline": [100, 100]}
    assert study.weekly_intervals([], "direction") == {}


def test_baseline_vs_filtered_paired_delay():
    samples = [dict(setup(i), net=v, direction=i>0, books={}, delayed={"state":"WAIT_GAP"})
               for i,v in enumerate([-300, 100, -50])]
    samples[-1].update(delayed=dict(state="PRICED", net=-10))
    summary = study.totals(samples, "direction")
    assert summary["admitted"] == 2 and summary["delta"] == 300
    assert summary["net"] == 50 and summary["net_ex_best_month"] == 0
    assert summary["delayed_n"] == 1 and summary["delayed_base"] == -50 and summary["delayed"] == -10


def test_leave_out_study_rebuilds_history_instead_of_only_subtracting_pnl():
    rows = [dict(setup(i), net=100, books={}, delayed={"state":"PATH_GAP"}) for i in range(27)]
    assert study.replay_without(rows, lambda r: False)["admitted"] == 1
    assert study.replay_without(rows, lambda r: r is rows[0])["admitted"] == 0


def test_pair_identity_at_actual_exit_and_missing_leg():
    event = dict(setup(0), first=701, last=705, fees=5000, net=850)
    a = {701:(1000,), 705:(1100,)}
    b = {701:(900,), 705:(825,)}
    assert study.components(event, a, b) == dict(common=812.5, relative=5687.5, costs=5650, net=850)
    assert study.components(event, a, {701:(900,)}) is None
    with pytest.raises(MissingEvidence, match="ATTRIBUTION_MISMATCH"):
        study.components(dict(event, net=1000), a, b)
