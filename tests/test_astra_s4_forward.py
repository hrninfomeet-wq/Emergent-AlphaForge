"""Forward expiry observability through genuine MarketCut validation over an in-memory DB."""
import asyncio
import json

import pytest

from app.option_engine import market, market_inputs, quote_window
from app.option_engine.config import GRACE_MS, Session
from scripts import astra_s4_forward as audit

S = Session("NIFTY", "2026-12-29")
M = audit.FIRST


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *args):
        return self

    async def to_list(self, length):
        assert 0 < length <= 4097
        return self.rows[:length]


class Tape:
    """No insert, update, order, subscription or network methods exist on the fixture."""

    def __init__(self, minute=M, s=S):
        self.s = s
        self.docs = {}
        self.warehouse = []
        self.archives = []
        self.master = dict(known_ms=s.at(530), symbol=s.symbol, session=s.day, expiry=s.day,
                           terms=[], future=None)
        for number, side in enumerate(("CE", "PE")):
            token = f"{s.study.segment}|{300+number}"
            self.master["terms"].append(dict(instrument_key=token, contract_key=token+"|"+s.day,
                                             tick_paise=5, lot_size=65, side=side,
                                             strike_paise=1_000_000, expiry=s.day))
        self.docs[f"market-v1:{s.symbol}:{s.day}"] = self.master
        self.put = self.master["terms"][1]
        self.key = self.put["contract_key"]
        self.lookups = []
        for m in range(835, 902):
            end = s.at(m)
            close = 1_000_600 if minute and m == minute-1 else 1_000_000
            primary = dict(end_ms=end, received_ms=end+3500, final=True)
            spot = dict(primary, key=s.index_key, open=1_000_000, high=max(close, 1_000_500),
                        low=999_500, close=close)
            option = dict(primary, key=self.key, open=925, high=965, low=910, close=950, volume=2000)
            name = market_inputs._key(s, m)
            self.docs[name] = dict(_id=name, symbol=s.symbol, session=s.day, expiry=s.day,
                                   source=market_inputs.SOURCE, minute=m, master_ms=self.master["known_ms"],
                                   requested_ms=end+3000, received_ms=end+3500,
                                   bars={self.key: option, s.index_key: spot})
            cut = end+GRACE_MS
            key = quote_window._key(s, cut)
            token = self.put["instrument_key"]
            tick = dict(instrument_key=token, contract_key=self.key, expiry_date=s.day,
                        source="upstox_ws_v3", initial_snapshot=False,
                        ts=cut-500, received_ts=cut-400, ingest_ts=cut-100,
                        best_bid_price=9.45, best_ask_price=9.55,
                        best_bid_quantity=65, best_ask_quantity=65)
            self.docs[key] = dict(symbol=s.symbol, session=s.day, expiry=s.day,
                                  master_ms=self.master["known_ms"], cutoff=cut, keys=[token], ticks=[tick])

    def __getitem__(self, collection):
        assert collection == market.BOOKS
        return self

    async def find_one(self, query, **kwargs):
        doc = self.docs.get(query["_id"])
        if doc and "cutoff" in doc:
            self.lookups.append(doc["cutoff"])
        return doc

    def find(self, criteria):
        key = criteria["_id"]
        return Cursor([row for name, row in self.docs.items() if key["$gte"] <= name <= key["$lte"]])

    @property
    def options_1m(self):
        class Empty:
            def find(self, query):
                return Cursor([])
        return Empty()

    @property
    def candles_1m(self):
        class Warehouse:
            def find(_, query, *, max_time_ms):
                self.archives.append(query)
                assert max_time_ms == 1200 and len(query["ts"]["$in"]) <= 49
                return Cursor(self.warehouse)
        return Warehouse()

    def tick(self, m):
        return self.docs[quote_window._key(self.s, self.s.at(m)+GRACE_MS)]["ticks"][0]

    def bars(self, m):
        return self.docs[market_inputs._key(self.s, m)]["bars"]

    def check(self, minute, offset=GRACE_MS):
        self.lookups.clear()
        when = self.s.at(minute)+offset
        result = asyncio.run(audit.checkpoint(self, self.s, when))
        assert result["observation_only"] and all(t <= when for t in self.lookups)
        return json.loads(json.dumps(result))


@pytest.fixture(autouse=True)
def flags(monkeypatch):
    for key in ("OBSERVER", "BOOKS", "MARKET_INPUTS", "LOCAL_WS"):
        monkeypatch.setenv("ALPHAFORGE_ASTRA_"+key, "1")


def test_preflight_reports_source_and_master_separately(monkeypatch):
    t = Tape()
    v = t.check(839)
    assert v["phase"] == "PREFLIGHT" and v["status"] == "MASTER_READY"
    assert v["probe"]["state"] == "SPOT_READY" and v["expected"] == 0
    t.bars(839).pop(S.index_key)
    assert t.check(839)["probe"]["state"] == "SPOT_GAP"
    monkeypatch.setenv("ALPHAFORGE_ASTRA_BOOKS", "0")
    assert t.check(839)["status"] == "INPUTS_DISABLED"


def test_wrong_day_expiry_and_master():
    t = Tape()
    assert t.check(-1)["status"] == t.check(1440)["status"] == "WRONG_SESSION_DATE"
    t.master["expiry"] = "2027-01-05"
    assert t.check(839)["status"] == "NOT_EXPIRY_DAY"
    t.master["expiry"] = S.day
    t.master["known_ms"] = S.at(841)
    assert t.check(M)["status"] == "INVALID_MASTER"
    t.docs.clear()
    assert t.check(840)["status"] == "NO_MASTER"


@pytest.mark.parametrize("s", [S, Session("SENSEX", "2026-12-31")])
def test_first_and_last_cut_replay(s):
    for minute in (M, 889):
        t = Tape(minute, s)
        before = t.check(minute, GRACE_MS-1)
        assert before["signal"] is None and before["expected"] == minute-M
        at = t.check(minute)
        assert at["status"] == "OBSERVED" and at["signal"]["minute"] == minute
        assert at["signal"]["book"]["quote_ms"] == s.at(minute)+GRACE_MS-400
        assert at["signal"]["premium_received_ms"] == s.at(minute)+3500
        assert at["quote_path"]["state"] == at["bar_comparator"]["state"] == "PENDING_ENTRY"
        assert t.check(minute+1)["quote_path"]["state"] == "TRACKING_BIDS"
        assert t.check(minute+10)["bar_comparator"]["state"] == "PENDING_EXIT"
        final = t.check(905)
        assert final["phase"] == "FINAL" and final["observed"] == final["complete"] == final["expected"] == 33
        assert final["signal"] == at["signal"] and final == t.check(905)
        for label in ("quote_path", "bar_comparator"):
            path = final[label]
            assert path["last"]-path["first"] == 10 and path["reason"] == "TIME"
            assert path["net"] == (path["exit"]-path["entry"])*65-path["fees"]
        assert final["quote_path"]["observations"] == 11
        assert final["quote_path"]["state"] == "SIMULATED_BOOKS"
        assert final["bar_comparator"]["state"] == "PRICED"


def test_no_break_and_continuation_never_signal():
    t = Tape(None)
    assert t.check(840)["status"] == "RANGE_FORMING"
    assert t.check(888)["status"] == "SCANNING"
    assert t.check(889)["status"] == "NO_SETUP"
    assert not t.lookups
    t = Tape()
    t.bars(M)[S.index_key].update(high=1_000_800, close=1_000_800)
    assert t.check(905)["status"] == "NO_SETUP"


def test_data_gap_is_not_no_setup_or_permission_to_skip_a_strike():
    t = Tape()
    t.bars(M).pop(t.key)
    v = t.check(905)
    assert v["status"] == "INCOMPLETE_COVERAGE"
    assert v["observed"] == 33 and v["complete"] == 32
    assert v["rejections"][0]["reason"] == "MISSING_PREMIUM"
    t = Tape(None)
    t.bars(845).pop(S.index_key)
    assert t.check(852)["status"] == "RANGE_GAP"
    v = t.check(905)
    assert v["status"] == "INCOMPLETE_COVERAGE" and v["observed"] == 0


def test_veto_and_invalid_bar_are_distinct():
    t = Tape()
    t.bars(M)[t.key].update(open=950)
    assert t.check(905)["status"] == "NO_ELIGIBLE_REJECTION"
    assert not t.lookups
    t.bars(M)[t.key].update(open=945, close=951)
    assert t.check(M)["reasons"] == {"INVALID_PREMIUM": 1}
    t.bars(M)[t.key].update(received_ms=S.at(M)+GRACE_MS+1)
    assert t.check(M)["reasons"] == {"INVALID_RECEIPT_BAR": 1}


@pytest.mark.parametrize("change", [
    dict(received_ts=S.at(M)+GRACE_MS-1001, ts=S.at(M)+GRACE_MS-1001),
    dict(ingest_ts=S.at(M)+GRACE_MS+1), dict(initial_snapshot=True),
    dict(contract_key="other"), dict(expiry_date="2027-01-05"),
    dict(received_ts=S.at(M)+GRACE_MS+1), dict(inferred_clock=True),
])
def test_late_or_mismatched_decision_book_fails_closed(change):
    t = Tape()
    t.tick(M).update(change)
    v = t.check(M)
    assert v["status"] == "INCOMPLETE_COVERAGE" and not v["signal"]


def test_first_observation_only_and_unknown_earlier_case():
    t = Tape()
    t.bars(M+3)[S.index_key].update(close=1_000_700, high=1_000_700)
    v = t.check(905)
    assert v["signal"]["minute"] == M and v["reasons"]["ALREADY_SELECTED"] == 1
    t.tick(M)["initial_snapshot"] = True
    v = t.check(905)
    assert v["status"] == "OBSERVED_AFTER_GAP" and v["signal"]["minute"] == M+4


def test_independent_entry_quote_and_path_gaps():
    t = Tape()
    t.tick(M+1).update(best_bid_price=39, best_ask_price=39.05)
    assert t.check(905)["quote_path"]["state"] == "INVALID_STOP_OR_BUDGET"
    t.tick(M+1)["initial_snapshot"] = True
    v = t.check(905)
    assert v["quote_path"]["state"] == "ENTRY_UNPRICED" and v["bar_comparator"]["state"] == "PRICED"
    t = Tape()
    t.tick(M+3)["initial_snapshot"] = True
    t.bars(M+4).pop(t.key)
    v = t.check(905)
    assert v["quote_path"]["state"] == "EXIT_PATH_GAP"
    assert v["bar_comparator"]["state"] == "PATH_GAP"
    assert all("net" not in v[k] for k in ("quote_path", "bar_comparator"))


def test_book_and_closed_bar_stops_are_independent():
    t = Tape()
    t.tick(M+2).update(best_bid_price=7.55, best_ask_price=7.60)
    t.bars(M+3)[t.key]["low"] = 750
    v = t.check(905)
    assert v["quote_path"]["last"] == M+2 and v["quote_path"]["reason"] == "STOP"
    assert v["bar_comparator"]["last"] == M+3 and v["bar_comparator"]["reason"] == "STOP"
    assert v["quote_path"]["stop"] == v["bar_comparator"]["stop"] == 760


def test_invalid_later_receipt_does_not_erase_prior_signal():
    t = Tape()
    first = t.check(M)["signal"]
    t.bars(M+20)[S.index_key]["received_ms"] += GRACE_MS
    later = t.check(905)
    assert first == later["signal"] and later["observed"] == 30
    assert later["quote_path"]["state"] == "SIMULATED_BOOKS"


def test_missing_depth_does_not_count_as_a_completed_cut():
    t = Tape()
    t.tick(M).update(best_bid_quantity=None)
    assert t.check(905)["status"] == "INCOMPLETE_COVERAGE"
    t.tick(M).update(best_bid_quantity=1)
    assert t.check(905)["status"] == "NO_ELIGIBLE_REJECTION"
    t.tick(M).update(best_bid_quantity=65, best_ask_price=10)
    assert t.check(905)["status"] == "NO_ELIGIBLE_REJECTION"


def warehouse_spot(m, **changes):
    end = S.at(m)
    original = dict(instrument=S.symbol, ts=end-60_000, bar_end_ms=end, bar_revision=1,
                    open=10000., high=10005., low=9995., close=10000., volume=0,
                    bar_source="upstox_ws_v3", bar_status="final", available_ms=end+GRACE_MS)
    original.update(changes)
    return original


def test_only_missing_spot_slots_can_use_original_timed_ws_versions():
    t = Tape()
    t.warehouse = [warehouse_spot(M, close=9995)]
    assert t.check(M)["spot"]["warehouse_recovered"] == 0 and not t.archives
    t.bars(M).pop(S.index_key)
    # The later corrected version must not influence this first decision.
    t.warehouse = [warehouse_spot(M, close=10010, high=10020, bar_source="other",
                                  available_ms=S.at(M)+GRACE_MS+1, bar_revision=2,
                                  bar_history=[warehouse_spot(M, available_ms=S.at(M)+117)])]
    result = t.check(M)
    assert t.archives == [{"instrument": S.symbol, "ts": {"$in": [S.at(M-1)]}}]
    assert result["spot"]["warehouse_minutes"] == [M] and result["spot"]["warehouse_recovered"] == 1
    assert result["signal"]["spot_source"] == "candles_1m/upstox_ws_v3"
    assert result["signal"]["spot_revision"] == 1 and result["signal"]["spot_received_ms"] == S.at(M)+117
    t.bars(M).pop(t.key)
    assert t.check(M)["reasons"] == {"MISSING_PREMIUM": 1}


@pytest.mark.parametrize("change", [
    dict(available_ms=S.at(M)-1), dict(available_ms=S.at(M)+GRACE_MS+1),
    dict(available_ms=None), dict(bar_status="partial"), dict(bar_source="upstox_rest"),
    dict(instrument_key="BSE_INDEX|SENSEX"), dict(instrument="SENSEX"),
    dict(ts=S.at(M-2)), dict(bar_end_ms=S.at(M+1)), dict(bar_end_ts=S.at(M-1)),
    dict(repair_pending_ms=S.at(M)+1), dict(high=9900), dict(low=0),
])
def test_spot_warehouse_rejects_ineligible_rows(change):
    t = Tape()
    t.bars(M).pop(S.index_key)
    t.warehouse = [warehouse_spot(M, **change)]
    assert t.check(M)["reasons"] == {"MISSING_RANGE_BAR": 1}


def test_ambiguous_or_invalid_primary_is_never_replaced():
    t = Tape()
    t.bars(M)[S.index_key]["received_ms"] = S.at(M)+GRACE_MS+1
    t.warehouse = [warehouse_spot(M)]
    assert t.check(M)["reasons"] == {"MISSING_RANGE_BAR": 1} and not t.archives
    t.bars(M).pop(S.index_key)
    t.warehouse.append(warehouse_spot(M, close=9998))
    assert t.check(M)["reasons"] == {"MISSING_RANGE_BAR": 1}
