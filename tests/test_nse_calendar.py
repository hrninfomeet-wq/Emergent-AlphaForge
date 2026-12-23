"""Tests for the NSE/BSE holiday calendar (slice 6 polish).

These dates are confirmed against the actual gaps observed in the spot
warehouse on 2026-05-29. Re-running these tests is an early warning if the
calendar ever drifts from reality.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from datetime import datetime  # noqa: E402

from app.nse_calendar import (  # noqa: E402
    available_calendar_years,
    calendar_for_year,
    expected_trading_days,
    holidays_in_range,
    is_market_holiday,
    is_trading_day,
    is_weekend,
    market_status,
    trading_days_in_range,
)


# ---- market_status (live-cockpit signal) -----------------------------------


def test_market_status_open_during_regular_session():
    s = market_status(datetime(2026, 1, 27, 10, 0))  # Tuesday, regular hours
    assert s["is_open"] is True
    assert s["phase"] == "open"
    assert s["is_trading_day"] is True


def test_market_status_boundaries():
    # 09:15 is the open; 15:30 is the close (not open at the close minute).
    assert market_status(datetime(2026, 1, 27, 9, 15))["phase"] == "open"
    assert market_status(datetime(2026, 1, 27, 9, 0))["phase"] == "pre_open"
    assert market_status(datetime(2026, 1, 27, 15, 30))["phase"] == "closed"
    assert market_status(datetime(2026, 1, 27, 16, 0))["is_open"] is False


def test_market_status_holiday_and_weekend():
    holiday = market_status(datetime(2026, 1, 26, 11, 0))  # Republic Day (Monday)
    assert holiday["phase"] == "holiday" and holiday["is_open"] is False
    weekend = market_status(datetime(2026, 1, 31, 11, 0))  # Saturday
    assert weekend["phase"] == "weekend" and weekend["is_open"] is False


def test_known_holidays_are_recognised():
    assert is_market_holiday("2024-12-25")  # Christmas 2024
    assert is_market_holiday("2025-03-14")  # Holi 2025
    assert is_market_holiday("2025-08-15")  # Independence Day 2025
    assert is_market_holiday("2026-01-26")  # Republic Day 2026


def test_regular_weekday_is_not_holiday():
    assert not is_market_holiday("2025-04-15")  # Tuesday after Holi
    assert not is_market_holiday("2026-05-26")  # Tuesday before Eid


def test_is_trading_day_excludes_weekend_and_holidays():
    assert is_trading_day("2025-04-15")          # Tuesday, not holiday
    assert not is_trading_day("2025-04-19")      # Saturday
    assert not is_trading_day("2025-04-20")      # Sunday
    assert not is_trading_day("2025-04-18")      # Good Friday
    assert not is_trading_day("not-a-date")      # malformed input is safe


def test_expected_trading_days_excludes_holidays_and_weekends():
    """A 1-week window with one mid-week holiday should count 4 trading days."""
    # 2025-04-14 Mon (Ambedkar Jayanti) - holiday; 18 Good Friday holiday
    # Mon-Fri 14-18 -> normally 5 weekdays, minus 2 holidays = 3 trading days
    assert expected_trading_days("2025-04-14", "2025-04-18") == 3


def test_expected_trading_days_skips_weekend_only_window():
    assert expected_trading_days("2025-04-19", "2025-04-20") == 0


def test_long_window_against_real_observation():
    """Window 2024-11-27 -> 2026-05-26 (the actual warehouse range observed
    on 2026-05-29) should have 370 trading days, matching what the spot
    warehouse contains for each index after backfill (368 weekdays minus holidays
    + 2 Budget Saturday sessions on 2025-02-01 and 2026-02-01)."""
    n = expected_trading_days("2024-11-27", "2026-05-26")
    assert n == 370, f"expected 370 trading days, got {n}"


def test_budget_saturdays_count_as_trading_days():
    assert is_trading_day("2025-02-01")  # Budget Saturday 2025
    assert is_trading_day("2026-02-01")  # Budget Saturday 2026
    # Regular Saturday is not a trading day
    assert not is_trading_day("2025-02-08")


def test_holidays_in_range_returns_sorted_subset():
    holidays = holidays_in_range("2025-03-01", "2025-04-30")
    # These are the 2025 holidays that fall in this range
    expected = ["2025-03-14", "2025-03-31", "2025-04-10", "2025-04-14", "2025-04-18"]
    assert holidays == expected


def test_trading_days_in_range_excludes_holidays_and_weekends():
    days = trading_days_in_range("2025-04-14", "2025-04-18")
    assert days == ["2025-04-15", "2025-04-16", "2025-04-17"]


def test_available_calendar_years_covers_curated_range():
    years = available_calendar_years()
    assert years == [2024, 2025, 2026, 2027]


def test_calendar_for_year_returns_labeled_holidays():
    cal = calendar_for_year(2026)
    assert cal["year"] == 2026
    assert cal["holiday_count"] == len(cal["holidays"])
    # Every holiday carries a date, a human label, and a weekday name.
    republic = next(h for h in cal["holidays"] if h["date"] == "2026-01-26")
    assert republic["label"] == "Republic Day"
    assert republic["weekday"] == "Monday"
    # Holidays are sorted ascending.
    dates = [h["date"] for h in cal["holidays"]]
    assert dates == sorted(dates)


def test_calendar_for_year_surfaces_special_saturday_sessions():
    cal = calendar_for_year(2026)
    session_dates = [s["date"] for s in cal["special_sessions"]]
    assert "2026-02-01" in session_dates
    budget = next(s for s in cal["special_sessions"] if s["date"] == "2026-02-01")
    assert "Budget" in budget["label"]
    assert budget["weekday"] == "Sunday"


def test_calendar_for_year_empty_for_uncurated_year():
    cal = calendar_for_year(2099)
    assert cal["holidays"] == []
    assert cal["special_sessions"] == []
    assert cal["holiday_count"] == 0
