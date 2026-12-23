"""2027 cash and index derivatives. NSE/CMTR/78111, NSE/FAOP/78112 and BSE 20261222-8."""

from datetime import datetime

import pytest

from app.live.session_clock import describe_session
from app.nse_calendar import calendar_for_year, is_trading_day, market_status, trading_days_in_range
from app.option_engine import daily
from app.option_engine.config import IST, OPEN, Session
from app.option_engine.terms import MissingEvidence, front
from app.session_spec import OPTIONS, SPOT, session_spec


# The three exchange notices agree on the ten weekday closures. The last
# date is excluded from normal trading while the special hours are pending.
WEEKDAY_HOLIDAYS = [
    "2027-01-26", "2027-03-10", "2027-03-22", "2027-03-26", "2027-04-14",
    "2027-04-15", "2027-04-19", "2027-05-17", "2027-06-16", "2027-10-29",
]


def test_2027_calendar_lists_weekday_closures_and_marks_muhurat_pending():
    cal = calendar_for_year(2027)
    assert cal["verified_through"] == 2027
    assert [h["date"] for h in cal["holidays"]] == WEEKDAY_HOLIDAYS
    assert all(h["label"] != "Market holiday" for h in cal["holidays"])
    assert "Muhurat" in cal["holidays"][-1]["label"]
    assert "pending" in cal["holidays"][-1]["label"]
    assert not any(s["date"] == "2027-10-29" for s in cal["special_sessions"])


@pytest.mark.parametrize("day", WEEKDAY_HOLIDAYS)
def test_exchange_closures_have_no_tradable_minutes_or_daily_prep(day):
    assert not is_trading_day(day)
    for segment in (SPOT, OPTIONS):
        spec = session_spec(day, segment)
        assert spec.expected_candles == 0
        assert not spec.contains(OPEN)
        assert not spec.in_cas(15 * 60 + 30)
    for symbol in ("NIFTY", "SENSEX"):
        assert daily._calendar(Session(symbol, day)) == "NO_REGULAR_SESSION"


def test_muhurat_has_no_regular_or_inferred_evening_open():
    for hour in (9, 10, 14, 18, 19):
        now = datetime(2027, 10, 29, hour, 20, tzinfo=IST)
        assert market_status(now)["phase"] == "holiday"
        clock = describe_session(now, eod_square_ist=None)
        assert clock["phase"] == "closed_day"
        assert clock["next_event"]["date"] == "2027-11-01"
    assert trading_days_in_range("2027-10-28", "2027-11-01") == ["2027-10-28", "2027-11-01"]


@pytest.mark.parametrize("day,start,spot_end,fo_end", [
    ("2024-11-01", 18 * 60, 19 * 60, 19 * 60),
    ("2025-10-21", 13 * 60 + 45, 14 * 60 + 45, 14 * 60 + 45),
    ("2026-11-08", 14 * 60 + 20, 15 * 60 + 30, 15 * 60 + 40),
])
def test_published_muhurat_sessions_preserve_half_open_windows(day, start, spot_end, fo_end):
    for segment, end in ((SPOT, spot_end), (OPTIONS, fo_end)):
        spec = session_spec(day, segment)
        assert spec.expected_candles == end - start
        assert not spec.contains(start - 1) and spec.contains(start)
        assert spec.contains(end - 1) and not spec.contains(end)
    assert daily._calendar(Session("SENSEX", day)) == "NO_REGULAR_SESSION"


@pytest.mark.parametrize("symbol", ["NIFTY", "SENSEX"])
def test_daily_prep_admits_only_regular_days_in_covered_years(symbol):
    for day in ("2027-01-01", "2027-10-28", "2027-11-01", "2027-12-31"):
        assert daily._calendar(Session(symbol, day)) == "READY"
    assert daily._calendar(Session(symbol, "2027-10-30")) == "NO_REGULAR_SESSION"
    assert daily._calendar(Session(symbol, "2028-01-03")) == "CALENDAR_UNVERIFIED"


@pytest.mark.asyncio
@pytest.mark.parametrize("day,reason", [
    ("2027-10-29", "NO_REGULAR_SESSION"),
    ("2028-01-03", "CALENDAR_UNVERIFIED"),
])
async def test_blocked_mornings_do_no_preparation_reads(monkeypatch, day, reason):
    monkeypatch.setattr(daily, "daily_enabled", lambda: True)
    monkeypatch.setattr(daily.daily_sources, "connection", lambda: pytest.fail("Unexpected provider lookup"))
    now = Session("NIFTY", day).at(daily.START)
    assert await daily.tick(None, lambda: now) is None
    for symbol in ("NIFTY", "SENSEX"):
        check = await daily.status(None, Session(symbol, day), now)
        assert (check["status"], check["master"]) == ("BLOCKED", reason)


@pytest.mark.parametrize("symbol,day,expiry,dte", [
    ("NIFTY", "2026-12-31", "2027-01-05", 3),
    ("SENSEX", "2026-12-31", "2027-01-07", 5),
    ("NIFTY", "2027-04-13", "2027-04-20", 2),
    ("SENSEX", "2027-01-25", "2027-01-28", 2),
])
def test_dte_counts_sessions_to_the_supplied_contract_only(symbol, day, expiry, dte):
    # Synthetic master entries test calendar arithmetic, not future listings.
    s = Session(symbol, day)
    cutoff = s.at(OPEN)
    row = {"underlying": symbol, "expiry_date": expiry, "first_seen_at": cutoff}
    assert front(s, [row], cutoff) == (expiry, dte)
    with pytest.raises(MissingEvidence, match="NO_CURRENT_MASTER"):
        front(s, [], cutoff)


@pytest.mark.parametrize("symbol,day,closed,later", [
    ("NIFTY", "2027-01-25", "2027-01-26", "2027-02-02"),
    ("SENSEX", "2027-04-13", "2027-04-15", "2027-04-22"),
])
def test_closed_front_expiry_cannot_roll_to_a_later_listing(symbol, day, closed, later):
    s = Session(symbol, day)
    rows = [{"underlying": symbol, "expiry_date": expiry} for expiry in (closed, later)]
    with pytest.raises(MissingEvidence, match="INVALID_EXPIRY_SESSION"):
        front(s, rows, s.at(OPEN))
