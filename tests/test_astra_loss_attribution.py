"""Loss attribution uses simulation signs, original lot sizes and prior stop state."""
import pytest

from tools.astra_loss_attribution import account, s5_exit, summaries


def test_adverse_ticks_and_fees_are_charged_once():
    # Pre-slippage movement +200 paise, 2*5*10 friction, 120 charges.
    row = dict(lot=10, day="a", base=-20, stress=-120, ten=5)
    case = account(row, (600, 602, 1005, 1015, 120, "STOP"), "False")
    summary = summaries([case, dict(base=None)])
    assert case["kept"] is False and summary["signals"] == 2 and summary["priced"] == 1
    assert (summary["movement"], summary["slip"], summary["fees"], summary["net"]) == (200, 100, 120, -20)
    assert summary["wins"] == 0 and summaries([dict(base=None)]) == {"signals":1, "priced":0}
    with pytest.raises(ValueError):
        account(row, (600, 602, 1005, 1015, 119, "STOP"), "True")


def test_stopped_winners_are_wins_and_day_is_not_a_trade():
    r = dict(lot=10, day="a", base=100, stress=-5, ten=None)
    win = account(r, (600, 603, 1000, 1020, 100, "STOP"), "True")
    stats = summaries([win, dict(win, first=610, last=615)])
    assert stats["wins"] == 2 and stats["ten"] is None
    assert stats["ex_best_day"] == 0 and stats["ex_best_trade"] == 100


def test_prior_stop_beats_unordered_same_bar_high():
    # 65% of 1005 rounds up to a 655 floor. An intrabar high cannot undo the hit.
    assert s5_exit({1: (1000, 2000, 655, 1700)}, 1, 1005) == (2, "STOP", "initial", 655, 1005)


@pytest.mark.parametrize("high,stage,stop", [(1400, "breakeven", 1000), (1800, "peak", 1440)])
def test_new_floor_starts_with_close_then_next_low(high, stage, stop):
    bars = {1: (995, high, 900, high), 2: (high, high, stop, stop)}
    assert s5_exit(bars, 1, 1000) == (3, "STOP", stage, stop, high)
    assert s5_exit(bars, 1, 1000, end=2)[1:3] == ("TIME_EXIT", "time")
    assert s5_exit({1:(995, high, 900, stop)}, 1, 1000)[1:3] == ("TRAIL_CLOSE", stage)
