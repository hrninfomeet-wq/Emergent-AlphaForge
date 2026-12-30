"""Eligibility and denominator checks for the offline Flow comparison."""
from tools.astra_flow_retrospective import FILTERS, compare, money, verdict

BOOK = dict(state="OBSERVED", bid_lot=True, ask_lot=True, spread_bp=45,
            bid_holding=True, opposite_fading=True, pressure=.1, opposing_pressure=-.08, depth=-.15)
GAIN = dict(state="OBSERVED", outpaced=True)


def test_features_are_not_votes_on_missing_evidence():
    assert all(verdict(GAIN, BOOK).values())
    assert verdict({"state": "CHAIN_GAP"}, BOOK)["premium"] is None
    only = verdict(GAIN, {"state": "SPOT_WINDOW_GAP"})
    assert only["premium"] and all(only[k] is None for k in FILTERS if k != "premium")
    partial = verdict(GAIN, dict(BOOK, depth=None))
    assert partial["all"] is partial["pressure"] is None and partial["hold"]
    assert not verdict(GAIN, dict(BOOK, spread_bp=45.01))["liquidity"]
    assert not verdict(GAIN, dict(BOOK, opposing_pressure=-.0799))["pressure"]


def test_unknown_fill_and_missing_feature_are_neither_losers_nor_saved_opportunities():
    def case(net, keep, day="a"):
        return dict(base=money(net), rules={"hold": keep}, day=day)
    result = compare([case("-100", False), case("1.25", False), case("-1", False, "b"),
                      case("0.25", True), case(None, False), case("-150", None)], "hold", "base")
    assert (result["total"], result["priced"], result["usable"], result["unmatched"]) == (6, 5, 4, 1)
    assert (result["avoided"], result["missed"], result["after"]) == (2, 1, 25)
    assert result["change"] == 9975 and result["excluding_best"] == 100
