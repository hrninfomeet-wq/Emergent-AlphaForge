"""Guard the fixed confirmation, quote availability and whole-week comparisons."""
import pytest

from app.option_engine.config import Session
from app.option_engine.terms import MissingEvidence
from scripts.astra_exit_study import confirm, paired
from scripts.astra_history_s5 import price

S = Session("NIFTY", "2026-12-24")


def test_confirmation_inclusive_level_strict_direction_and_fixed_window():
    assert confirm("CE", 600, 10000, 15000, 10, 11) == "CONFIRMED"
    assert confirm("PE", 600, 10000, 15000, 11, 10) == "CONFIRMED"
    assert confirm("PE", 600, 10000, 15000, 11, 11) == "SPOT_NOT_ALIGNED"
    assert confirm("CE", 600, 10000, 14995, 10, 11) == "LOST_LEVEL"
    assert confirm("CE", 600, 10000, 14995, 11, 10) == "BOTH_FAILED"
    assert confirm("CE", 839, 10000, 15000, 10, 11) == "OUTSIDE_WINDOW"
    with pytest.raises(MissingEvidence):
        confirm("CE", 600, 0, 15000, 10, 11)


def test_failure_not_filled_at_the_close_or_immediate_boundary():
    bars = {602:(15000,15100,14700,14995), 603:(14900,15200,14600,15200),
            604:(15100,15400,14900,15100), 605:(15100,15100,15100,15100)}
    r = price(S,601,bars,65,1,horizon=3,failure_reference=10000)
    assert (r["entry_minute"],r["reason"],r["exit_minute"],r["exit_paise"]) == (602,"BREAKOUT_FAILED",604,15095)
    assert price(S,601,bars,65,1,horizon=3)["reason"] == "TIME_EXIT"
    bars[602] = (15000,15100,14700,15000)
    assert price(S,601,bars,65,1,horizon=3,failure_reference=10000)["reason"] == "TIME_EXIT"


def test_resting_stop_and_peak_trail_have_priority():
    path = {602:(15000,15100,9400,14700), 603:(14900,15200,14600,15200)}
    r = price(S,601,path,65,1,failure_reference=10000)
    assert (r["reason"],r["exit_minute"]) == ("STOP",603)
    path[602] = (15000,22000,14700,14995)
    assert price(S,601,path,65,1,failure_reference=10000)["reason"] == "TRAIL_CLOSE"
    path[602] = (15000,15100,14700,14995)
    assert price(S,601,path,65,1,failure_reference=10000)["state"] == "EXIT_PATH_GAP"


def test_paired_calendar_week_skips_are_not_missing_results():
    skip = dict(day="2026-12-21",original=dict(net_paise=50),status="LOST_LEVEL")
    kept = dict(day="2026-12-22",original=dict(net_paise=20),status="CONFIRMED",
                candidate=dict(net_paise=-10,stress=-20,reason="STOP"))
    stats = paired([skip,kept],"candidate")
    assert stats["paired_change_95"] == [-80,-80] and stats["weeks"] == 1
    assert stats["skipped_winners"] == 1 and stats["flipped_winners"] == 1
    with pytest.raises(MissingEvidence):
        paired([dict(skip,status="CONFIRMED")],"candidate")
