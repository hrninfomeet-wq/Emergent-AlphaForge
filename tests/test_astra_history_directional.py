"""Historical proxy adapter. Fixtures are not market evidence."""
from unittest.mock import Mock

import pytest

from app.option_engine.config import OPEN, MINUTE, Session
from app.option_engine.strategies.directional import _bars
from app.option_engine.terms import MissingEvidence
from scripts.astra_history_directional import closed_prefix, cuts, ladder, snapshots, option_series, wide_terms


S = Session("NIFTY", "2026-12-24")
EXPIRY = "2026-12-29"


def bar(index, volume=1, price=101):
    return (S.at(OPEN + index), price, price, price, price, volume)


def test_real_zero_is_distinct_from_missing_minutes():
    rows = closed_prefix(S, "future", [bar(0), bar(1, 0), bar(2), bar(3), bar(4)], future=True)
    assert _bars(S, rows, "future", 560, S.at(560), local_future=True)[-1]["volume"] == 4
    with pytest.raises(MissingEvidence, match="INVALID_FUTURE_WINDOW"):
        _bars(S, rows, "future", 560, S.at(560))
    assert len(closed_prefix(S, "future", [bar(0), bar(2)], future=True)) == 1
    with pytest.raises(MissingEvidence, match="DUPLICATE_MINUTE"):
        closed_prefix(S, "future", [bar(0), bar(0)])
    invalid = closed_prefix(S, "future", [bar(0), bar(1, 0, 102), bar(2), bar(3), bar(4)], future=True)
    with pytest.raises(MissingEvidence, match="UNVERIFIED_QUIET_MINUTE"):
        _bars(S, invalid, "future", 560, S.at(560), local_future=True)


def snapshot(minute):
    return dict(ts=S.at(minute) - MINUTE, captured_at_ms=S.at(minute) - 5000,
                received_at_ms=S.at(minute) - 4400, strikes=[
                    dict(strike=24500, ce=dict(instrument_key="NSE_FO|3200", delta=0.52, oi=33))])


def test_chain_proxy_excludes_late_and_discontinuous_observations():
    rows = [snapshot(560), snapshot(565), dict(snapshot(570), received_at_ms=S.at(570) + 1), snapshot(575)]
    result = snapshots(S, EXPIRY, rows)
    assert not result[560]["delta"] and 570 not in result and not result[575]["delta"]
    leg = result[565]["delta"]["NSE_FO|3200|2026-12-29"]
    assert leg["value"] == .52 and leg["proxy"] == "upstox_rest_v2"
    assert leg["seen_ms"] == S.at(565) - 4400


def test_ladder_validates_expired_broker_token_suffix():
    db = Mock()
    rows = [dict(instrument_key=f"NSE_FO|{i}|29-12-2026", contract_key=f"NSE_FO|{i}|{EXPIRY}",
                 strike=24500 + 50 * (i // 2), side=("CE", "PE")[i % 2], lot_size=65) for i in range(6)]
    db.option_contracts.find.return_value = rows
    assert ladder(db, S, EXPIRY)["terms"][0]["instrument_key"] == "NSE_FO|0"
    rows[0]["instrument_key"] = "NSE_FO|0|28-12-2026"
    with pytest.raises(MissingEvidence, match="TOKEN_EXPIRY_MISMATCH"):
        ladder(db, S, EXPIRY)


def test_refuse_supplement_when_it_contradicts_warehouse(tmp_path):
    key = "NSE_FO|3200|" + EXPIRY
    term = dict(instrument_key="NSE_FO|3200", expiry=EXPIRY, strike=24500, side="CE", contract_key=key)
    db = Mock()
    db.options_1m.find.return_value = [dict(instrument_key=term["instrument_key"], contract_key=key,
        underlying="NIFTY", expiry_date=EXPIRY, side="CE", strike=24500, ts=S.at(OPEN),
        bar_end_ts=S.at(OPEN+1), open=100, high=100, low=100, close=100, volume=2)]
    (tmp_path / "options").mkdir()
    (tmp_path / "options" / "NIFTY-2026-12-24.json").write_text(
        '{"NSE_FO|3200|2026-12-29":[["2026-12-24T09:15:00+05:30",100,100,100,100,1,0]]}')
    with pytest.raises(MissingEvidence, match="OPTION_CONFLICT"):
        option_series(db, S, term, tmp_path)


@pytest.mark.parametrize("name", ["S1", "S2", "S6"])
def test_window_avoids_master_block(name):
    assert set(range(720, 810)).isdisjoint(cuts(name)) and 810 in cuts(name)


def test_sensitivity_freezes_symmetric_prior_strikes_without_later_spot():
    terms = [dict(strike=k, side=side) for k in range(24500, 25501, 50) for side in ("CE", "PE")]
    book = dict(terms=terms, listed_grid_v1=[50, 24500, 25500])
    picked = wide_terms(book, 2_502_499)
    assert len(picked) == 26
    assert {r["strike"] for r in picked} == set(range(24700, 25301, 50))
    terms.remove(picked[0])
    with pytest.raises(MissingEvidence, match="INCOMPLETE_WIDE_LADDER"):
        wide_terms(book, 2_502_499)


def test_cut_does_not_admit_a_prior_observation_after_its_boundary():
    early = snapshot(560)
    del early["received_at_ms"]
    late = snapshot(565)
    late["captured_at_ms"] = S.at(565) - 10
    del late["received_at_ms"]
    rows = snapshots(S, EXPIRY, [early, late])
    assert rows[560]["inferred_receipt"] and 565 not in rows
