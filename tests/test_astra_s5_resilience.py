"""No external data or account access."""
import pytest

from scripts import astra_s5_resilience as audit

S = audit.Session("NIFTY", "2026-12-24")
NOW = S.at(617)+10000
PE = "NSE_FO|63922|2026-12-29"
CE = "NSE_FO|64040|2026-12-29"
TERM = audit.spec(PE, "PE", 25300, 65)


def quote(offset, **kw):
    clock = NOW+offset
    return dict(instrument_key=TERM["instrument_key"], mode="full", source="upstox_ws_v3",
                stream_connection="test", initial_snapshot=False, ts=clock, received_ts=clock,
                ingest_ts=clock, best_bid_price=95, best_ask_price=95.1,
                best_bid_quantity=65, best_ask_quantity=65) | kw


@pytest.mark.parametrize(("row", "result"), [
    (quote(249), "NO_DELAYED_BOOK"),
    (quote(250, best_ask_price=95.20), "OFFER_IN_LIMIT"),
    (quote(250, best_ask_price=95.25), "ABOVE_LIMIT"),
    (quote(3000), "OFFER_IN_LIMIT"),
    (quote(3001), "NO_DELAYED_BOOK"),
    (quote(760, best_ask_quantity=64), "NO_DELAYED_BOOK"),
    (quote(760, contract_key=CE), "NO_DELAYED_BOOK"),
    (quote(760, inferred_clock=True), "NO_DELAYED_BOOK"),
])
def test_visible_offer_needs_real_clocks_size_and_limit(row, result):
    assert audit.quote_result([quote(0), row], TERM, NOW) == result


def test_invalid_last_decision_book_cannot_resurrect_older_price():
    bad = quote(-20, ts=NOW-400, received_ts=NOW-400)
    assert audit.quote_result([quote(-50), bad, quote(520)], TERM, NOW) == "NO_DECISION_BOOK"
    assert audit.quote_result([quote(0), quote(0), quote(520)], TERM, NOW) == "NO_DECISION_BOOK"


def test_remove_best_whole_session_and_do_not_turn_missing_into_zero():
    def priced(v):
        return dict(state="PRICED", net_paise=v)
    rows = [("a", priced(250)), ("a", priced(-150)), ("b", priced(120)),
            ("c", None), ("c", dict(state="UNPRICED"))]
    assert audit.stats(rows) == dict(triggers=4, priced=3, wins=2, net_inr=2.2, without_best_session_inr=1.0)


def test_unobserved_breakout_requires_reset_before_new_trigger():
    terms = {PE: dict(TERM, dte=2), CE: dict(audit.spec(CE, "CE", 25500, 65), dte=2)}
    data = {k: {} for k in terms}
    spot = {}
    for i in range(audit.REFERENCE-1, audit.history.EXIT+1):
        spot[i] = 25350
        for k in terms:
            p = 9000 if k == PE and (i in (564, 565) or i >= 567) else 6000
            bar = dict(contract_key=k, ts=S.at(i), received_ms=S.at(i+1), close_paise=p)
            data[k][i] = bar, (p, p, p, p)
    clean = audit.post_pin(S, terms, data, spot, set())
    blocked = audit.post_pin(S, terms, data, spot, {565})
    assert [r["id"] for r in clean] == [S.key + ":565:PE:signal"]
    assert [r["id"] for r in blocked] == [S.key + ":568:PE:signal"]


def test_cache_requires_complete_dated_pair_and_receipt_inside_cutoff():
    pins = {"PE": TERM, "CE": audit.spec(CE, "CE", 25500, 65)}
    m = 622
    end = S.at(m)
    bars = {k: dict(key=k, final=True, end_ms=end, received_ms=end+3407,
                    open=10000, high=10005, low=9995, close=10000, volume=65)
            for k in (PE, CE)}
    row = dict(_id=audit.market_inputs._key(S, m, archive=True), session=S.day, minute=m,
               source=audit.market_inputs.SOURCE, symbol=S.symbol, expiry=TERM["expiry"],
               identities={PE: ["PE", 2530000], CE: ["CE", 2550000]}, bars=bars,
               master_ms=S.at(555), requested_ms=end+3334, received_ms=end+3407)
    assert audit.retained_pair(S, m, row, pins)
    for patch in (dict(expiry=S.day), dict(identities={}), dict(received_ms=end+10001),
                  dict(bars={PE: bars[PE]}), dict(gaps={CE: "MISSING"})):
        assert not audit.retained_pair(S, m, row | patch, pins)
    for patch in (dict(volume=0), dict(close=10001), dict(final=False), dict(end_ms=end-60000)):
        altered = dict(row, bars=bars | {PE: bars[PE] | patch})
        assert not audit.retained_pair(S, m, altered, pins)
