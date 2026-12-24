"""Focused, offline checks for the S5 study. No live feed or database access."""
import pytest

from scripts import astra_history_s5 as h

S = h.Session("NIFTY", "2026-12-24")
KEY = "NSE_FO|63922|2026-12-29"


def test_historical_contract_identity_and_conflicts():
    row = dict(underlying=S.symbol, underlying_key=S.index_key, strike=25300, side="PE",
               lot_size=65, expiry_date="2026-12-29", instrument_key="NSE_FO|63922|29-12-2026")
    terms = h.terms_for(S, [row, dict(row, instrument_key="NSE_FO|63922")])
    assert list(terms) == [KEY] and terms[KEY]["dte"] == 2
    with pytest.raises(h.MissingEvidence, match="WRONG_TOKEN_EXPIRY"):
        h.terms_for(S, [dict(row, instrument_key="NSE_FO|63922|22-12-2026")])
    with pytest.raises(h.MissingEvidence, match="AMBIGUOUS_TERM"):
        h.terms_for(S, [row, dict(row, lot_size=40)])


def test_discovery_drops_unavailable_and_ranks_within_side():
    terms = {i: dict(side="PE" if i == 0 else "CE", strike=i, instrument_key=str(i)) for i in range(13)}
    prices = {i: 6250+i for i in terms}
    rows = h.shortlist(S, terms, prices)
    assert [r["strike"] for r in rows] == list(range(1, 11)) + [0]
    with pytest.raises(h.MissingEvidence, match="NO_DISCOVERY_PE"):
        h.shortlist(S, terms, prices | {0: 2495})


def test_malformed_strike_cannot_change_opening_selection():
    class Source:
        def find(self, *args):
            return self

        def hint(self, index):
            return []

    source = Source()
    source.options_1m = source
    term = dict(instrument_key="NSE_FO|63922", contract_key=KEY, side="PE", strike=25300,
                expiry="2026-12-29")
    row = dict(term, underlying=S.symbol, expiry_date=term["expiry"], ts=S.at(559),
               bar_end_ts=S.at(560), open=68.84, high=71, low=67.5, close=69.84, volume=10)
    minutes = h.Minutes(source, S, {KEY: term}, {(KEY, S.at(559)): row})
    with pytest.raises(h.MissingEvidence, match="OFF_GRID_OPENING"):
        minutes.load([KEY], 559, 559)


def test_signal_packet_uses_preceding_completed_minute_only():
    bars = {KEY: {559: ("old", None), 560: ("new", None)}}
    p = h.reference(S, 560, {559: 10, 560: 11}, bars, [KEY])
    assert p["spot"]["close"] == 10 and p["bars"] == ["old"]
    assert p["decision_ms"] == S.at(560)+10_000
    assert h.reference(S, 560, {}, bars, [KEY])["error"] == "MISSING_SPOT"
    assert h.reference(S, 560, {559: 10}, bars, [KEY, "other"])["error"] == "MISSING_TRADED_OPTION"


def test_entry_waits_full_minute_and_exit_uses_later_open():
    path = {600: (9000, 9000, 9000, 9000), 601: (10_000, 10_000, 6400, 6700),
            602: (5900, 6700, 5600, 6500)}
    priced = h.price(S, 600, path, 65, 1)
    assert priced["entry_minute"] == 601 and priced["entry_paise"] == 10_005
    assert priced["exit_minute"] == 602 and priced["exit_paise"] == 5895
    assert priced["gross_paise"] == (5895-10_005)*65
    assert priced["fees_paise"] > 4000
    assert priced["net_paise"] + priced["fees_paise"] == priced["gross_paise"]
    stressed = h.fixed_stress(S, priced, 65)
    assert stressed["gross_paise"] == priced["gross_paise"] - 650
    assert stressed["exit_minute"] == 602


def test_missing_candles_do_not_imply_exits_or_later_entries():
    path = {602: (10_000, 10_000, 10_000, 10_000)}
    assert h.price(S, 600, path, 65, 1)["state"] == "ENTRY_UNPRICED"
    assert h.price(S, 601, path, 65, 1)["state"] == "EXIT_PATH_GAP"


def test_ten_minute_horizon_starts_at_entry_minute():
    path = {i: (10_000, 10_000, 9900, 10_000) for i in range(601, 611)}
    path[611] = (11_000, 14_000, 3000, 5000)
    result = h.price(S, 600, path, 65, 1, horizon=10)
    assert result["entry_minute"] == 601 and result["exit_minute"] == 611
    assert result["exit_paise"] == 10_995
    assert h.price(S, 600, path, 65, 1)["state"] == "EXIT_PATH_GAP"


def test_intrabar_sequence_sensitivity_and_time_exit():
    path = {908: (10_000, 19_000, 9900, 18_000), 909: (17_000, 17_500, 16_000, 17_000),
            910: (19_000, 21_000, 1000, 3000)}
    standard = h.price(S, 907, path, 65, 1)
    assert standard["reason"] == "TIME_EXIT" and standard["exit_paise"] == 18_995
    alternate = h.price(S, 907, path, 65, 1, high_first=True)
    assert alternate["reason"] == "TRAIL_LOW" and alternate["exit_paise"] == 16_995


def test_cooldown_boundary_and_day_reset():
    def signal(m):
        return dict(minute=m, base_cost=dict(state="PRICED", exit_minute=m+5))
    first = dict(signals=[signal(570), signal(589), signal(590)])
    second = dict(signals=[signal(570)])
    assert [[t["minute"] for t in day["signals"]] for day in h.cooled([first, second])] == [[570, 590], [570]]


def test_recorded_quote_gate_uses_receipts_after_joint_decision():
    now = S.at(617) + 20_000
    event = dict(decision_ms=now-10000, instrument_key="NSE_FO|63922", side="PE",
                 strike=25300, expiry="2026-12-29", evidence=dict(contract_key=KEY))
    class Journal:
        def find_one(self, *args):
            return dict(steps=[dict(result=dict(minute=617, decision_ms=now))])

    class Ticks:
        def find(self, query):
            return self

        def hint(self, index):
            return [dict(source="upstox_ws_v3", instrument_key="NSE_FO|63922", initial_snapshot=False,
                         stream_connection="a", mode="full", received_ts=now+i, ingest_ts=now+i+10,
                         ts=now-9999, best_ask_price=p, best_bid_price=p-.5,
                         best_ask_quantity=65, best_bid_quantity=65)
                    for i, p in [(-100, 100), (249, 99), (250, 101), (3000, 99)] if i+10 <= 3000]

    class Fake(dict):
        ticks = Ticks()

    result = h.recorded_gate(Fake({h.SHARED_JOURNAL: Journal()}), S, event, 65)
    assert result["asof"] == now
    assert result["state"] == "NO_OFFER_IN_LIMIT"
    assert result["limit"] == 10_015 and result["lowest_later_ask"] == 10_100
