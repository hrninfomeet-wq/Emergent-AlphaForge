"""Replay five-minute position rules against the original, dated one-lot setup.

No delta solver or execution client. Historical candle availability and chain
capture clocks are the same research assumptions used by the entry study.
"""
from collections import Counter

from app.option_engine.config import GRACE_MS, MINUTE, OPEN
from app.option_engine.strategies import directional
from app.option_engine.terms import require
from scripts import astra_history_directional as history


def entry_thesis(db, root, s, event):
    """Older candidates omitted the actual pinned pair and the armed breakout wick."""
    arm, key = event["strategy"], event["contract_key"]
    thesis = event.get("thesis")
    if not thesis and arm == "S2":
        thesis = dict(contract_key=key, side=event["side"], tick=event["tick_paise"],
                      decision_ms=event["decision_ms"])
    if not thesis:
        end = (event["decision_ms"]-s.at(0))//MINUTE
        counts = dict(first={}, reasons=Counter(), evaluated=0, past_warmup=0, missing_or_rejected=0)
        run = dict(arms={arm: counts}, candidates=[])
        history.replay_day(root, db, s, run, arms=(arm,), through=end)
        same = [x for x in run["candidates"] if all(x[k] == event[k] for k in
                ("strategy", "decision_ms", "contract_key", "premium_paise", "structural_stop_paise",
                 "strike", "side", "expiry", "lot_size", "tick_paise"))]
        require(len(same) == 1, "UNVERIFIED_ENTRY_THESIS")
        thesis = same[0]["thesis"]
    require(thesis["contract_key"] == key and thesis["decision_ms"] == event["decision_ms"]
            and thesis["tick"] == event["tick_paise"] and thesis["side"] == event["side"],
            "THESIS_MISMATCH")
    return thesis


class Management:
    """Supply only immutable prefixes through the current closed five-minute cut."""

    def __init__(self, db, root, s, event):
        self.s, self.arm, self.expiry = s, event["strategy"], event["expiry"]
        self.thesis = entry_thesis(db, root, s, event)
        key = self.thesis["contract_key"]
        book = history.ladder(db, s, self.expiry)
        terms = {t["contract_key"]: t for t in book["terms"]}
        require(key in terms and all(terms[key][k] == event[k] for k in
                ("strike", "side", "instrument_key", "tick_paise", "lot_size")), "EXIT_CONTRACT_MISMATCH")
        fid, future = history.support(root, s, s.symbol)
        token, month = fid.rsplit("|", 1)
        self.common = dict(schema=directional.SCHEMA, symbol=s.symbol, session=s.day, master_ms=s.at(OPEN),
                           chain_complete=True, strike_step=book["listed_grid_v1"][0], volume_mode="minute_delta",
                           **book, future=dict(symbol=s.symbol, contract_key=fid, instrument_key=token,
                                               expiry=month, front=True))
        query = dict(instrument=s.symbol, ts={"$gte": s.at(OPEN), "$lt": s.at(910)})
        self.bars = {fid: future, s.index_key: history.closed_prefix(
            s, s.index_key, (history.minute_tuple(r) for r in db.candles_1m.find(query)))}
        required = {key}
        if self.arm == "S1":
            pair = self.thesis["pair"]
            require(len(pair) == 2 and all(k in terms for k in pair) and
                    {terms[k]["side"] for k in pair} == {"CE","PE"} and
                    len({terms[k]["strike"] for k in pair}) == 1, "INVALID_FROZEN_PAIR")
            required.update(pair)
        for k in required:
            self.bars[k] = history.option_series(db, s, terms[k], root, wide=event.get("mode", "").endswith("_wide"))
        self.chain = {}
        if self.arm == "S2":
            self.chain = history.snapshots(s, self.expiry, history.chain_rows(db, s, self.expiry, through=905))
            self.strike = terms[key]["strike_paise"]

    def check(self, minute, first, entry, floor):
        s, key = self.s, self.thesis["contract_key"]
        require(first < minute <= 905 and minute % 5 == 0, "INVALID_EXIT_CUT")
        frame = dict(self.common, bars={k: v[:minute-OPEN] for k, v in self.bars.items()},
                     end_ms=s.at(minute), received_ms=s.at(minute)+GRACE_MS,
                     position=dict(contract_key=key, entry_paise=entry, stop_paise=floor,
                                   filled_ms=s.at(first), partial_filled=False))
        prior = dict(scope=[self.arm,s.symbol,s.day,self.expiry], thesis=self.thesis)
        if self.arm == "S2":
            frame["oi"] = {}
            for tag, m in (("current", minute), ("prior", minute-15)):
                obs = self.chain.get(m, {}).get("oi", {}).get(key)
                require(obs and obs["strike_paise"] == self.strike and obs["side"] == self.thesis["side"],
                        "OI_EXIT_UNAVAILABLE")
                frame["oi"][tag] = {key: obs}
        # The ledger is one lot. Portfolio.intent rounds a 50% request to zero.
        # Only full exits can occur here. Do not synthesize bids from candle highs.
        state = directional.evaluate(self.arm, s, minute, self.expiry, frame, prior, local=True)
        require(state["reason"] == "TRACKING_POSITION", state["reason"])
        return state.get("exit_reason")
