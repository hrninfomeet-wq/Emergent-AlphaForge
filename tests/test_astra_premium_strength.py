"""Guards for historical premium estimation. No broker, Mongo or live engine imports."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from tools.astra_premium_strength import (clock_copy, evaluate, insert_upper,
                                           merge_bar, minute_rules, starts)


def test_decision_bar_never_used_even_ten_seconds_after_close():
    assert starts(240000) == starts(250000) == [60000, 120000, 180000]
    assert starts(239999)[-1] == 120000


def test_only_the_closed_price_interval_and_prior_signed_delta_matter():
    call = minute_rules("CE", 10000, 10250, 20000, 20500, .5)
    put = minute_rules("PE", 10000, 10250, 20000, 19500, -.5)
    assert call == put
    assert call["decisive"] is None and call["floor"] and call["d25"]
    assert not call["d50"] and not call["model"]
    assert minute_rules("PE", 10000, 10251, 20000, 19500, -.5)["model"]
    assert minute_rules("CE", 10000, 10100, 20000, 19500, .2)["decisive"] is False
    assert minute_rules("PE", 10000, 10101, 20000, 20500, None)["decisive"] is True
    assert minute_rules("CE", 10000, 10400, 20000, 20700, None)["model"] is None
    with pytest.raises(ValueError):
        minute_rules("PE", 10000, 10400, 20000, 20700, .2)


def test_alias_conflicts_and_empty_volume_fail_closed():
    data = {}
    merge_bar(data, 60, (1, 2, 1, 1.5, 300))
    merge_bar(data, 60, (1, 2, 1, 1.5, 300))
    assert data == {60: (100, 200, 100, 150, 300)}
    for bad in [(1, 2, 1, 1.6, 300), (1, 2, 1, 1.5, 0), (1, 2, 1, 3, 300)]:
        with pytest.raises(ValueError):
            merge_bar(data, 60, bad)


def test_estimated_receipts_do_not_rewrite_originals_or_erase_late_times():
    raw = [{"captured_at_ms": 1200, "_id": SimpleNamespace(
        generation_time=datetime.fromtimestamp(1, timezone.utc))},
        {"captured_at_ms": 1250, "received_at_ms": 11000}]
    assert [r["received_at_ms"] for r in clock_copy(raw, 1000)] == [2200, 11000]
    assert insert_upper(raw[:1])[0]["received_at_ms"] == 1999
    assert "received_at_ms" not in raw[0]


def test_archive_never_enters_receipt_arm_and_unknown_not_a_loss():
    r = dict(decision_ms=240000, premium={"state": "CHAIN_GAP"}, base=None, side="CE")
    bars = dict(spot=[10000, 10100, 10200], premium=[2000, 2000, 2060], grid=[True]*3,
                deltas=[.4, .5], clock="capture_only", chain_keep=False, same_triple=False,
                upper_before=False, upper_keep=True)
    case = evaluate(r, bars)
    assert case["base"] is None
    assert case["rules"]["receipt"] is case["rules"]["insert_bound"] is None
    assert case["rules"]["capture_only"] is False and case["rules"]["stable_triple"] is None
    assert case["rules"]["lag_model"] is False and case["rules"]["model"] is True
    with pytest.raises(ValueError):
        evaluate(dict(r, premium={"state": "OBSERVED"}), bars)
