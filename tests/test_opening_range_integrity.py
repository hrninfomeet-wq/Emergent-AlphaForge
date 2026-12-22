"""The regime decision cannot slide the opening window to the first received tick."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.indicator_groups import _compute_orb_width
from app.strategies.plugins.opening_range_regime_router import OpeningRangeRegimeRouter


def opening(day):
    return pd.DataFrame(dict(
        dt=pd.date_range(f"{day} 09:15", periods=32, freq="min", tz="Asia/Kolkata"),
        session_date=day, high=[1010.] + [1001.] * 31, low=1000.,
        cpr_p=1000., open=1000., close=1000.8, atr=1., regime="TREND"))


@pytest.mark.parametrize("defect", ["first", "inside", "duplicate", "partial", "nan", "infinite", "crossed"])
def test_broken_range_abstains_and_does_not_poison_tomorrow(defect):
    frame = opening("2026-12-16")
    if defect == "first":
        frame = frame.iloc[1:]
    elif defect == "inside":
        frame = frame.drop(index=12)
    elif defect == "duplicate":
        frame.loc[10, "dt"] = frame.loc[9, "dt"]
    elif defect == "partial":
        frame = frame.iloc[:20]
    else:
        frame.loc[6, "high"] = {"nan": np.nan, "infinite": np.inf, "crossed": 999.}[defect]
    both = pd.concat([frame, opening("2026-12-17")], ignore_index=True)
    values = _compute_orb_width(both, {})
    width = values["orb_width_pct_partial"]
    i = len(frame)-1
    strategy = OpeningRangeRegimeRouter()
    signal = strategy.evaluate(dict(both.iloc[i], orb_width_pct_partial=width.iloc[i]),
                               {}, strategy.default_params(), {"day_open": {"2026-12-16": 1000.}})
    assert signal.direction == "NONE"
    assert width.iloc[:i+1].isna().all()
    assert values["orb_width_pct_prior"].iloc[i+1:].isna().all()
    assert width.iloc[-1] == 1.0


def test_range_freezes_at_the_true_cutoff_and_ignores_later_extremes():
    frame = opening("2026-12-16")
    frame.loc[30, "high"] = 1200.
    width = _compute_orb_width(frame, {})["orb_width_pct_partial"]
    assert width.iloc[:30].isna().all()
    assert width.iloc[30:].tolist() == [1., 1.]
