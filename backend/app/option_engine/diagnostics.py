"""Read-only counts over the same verified prefix as the journal and chart."""

from collections import Counter

from .local_fields import MODE
from .terms import stamp

# Waiting for confirmation is distinct from missing the data to test a rule.
NO_SETUP = frozenset("""
    NO_EXPANSION DELTA_OUT_OF_BAND NO_DIRECTIONAL_CONFIRMATION NO_RECLAIM FUTURE_UNALIGNED
    OUTSIDE_TOP_THREE WEAK_VOLUME WEAK_CANDLE INSUFFICIENT_OI_DROP NO_CONFIRMED_RECLAIM
    NO_OI_DOMINANCE NO_FRESH_THETA_BREAK NO_OTM_PAIR_IN_BAND AMBIGUOUS_EXPIRY_BREAK
    WATCHING NO_CE_IN_REFERENCE_BAND NO_PE_IN_REFERENCE_BAND NO_DIVERGENCE AMBIGUOUS_BREAK
    ARM_INVALIDATED ARM_EXPIRED
""".split())
RESTRICTED = frozenset("""
    WINDOW_BLOCKED NOT_EXPIRY_DAY ENTRY_WINDOW OBSERVATION_WINDOW_CLOSED S5_COMPLETE
    S5_OBSERVER_DISABLED ALREADY_CONFIRMED OPENING_GAP_OVER_75_BPS VIX_VETO PRE_MOVE_VETO
    RANGE_VETO OPENING_VIX_VETO TREND_VETO OPENING_GAP DEAD_ZONE
""".split())
GAPS = frozenset("""
    UNPROVEN_MASTER CURRENT_MASTER_UNAVAILABLE CURRENT_EXPIRY_CONFLICT NO_S5_RECEIPT
    S5_READ_UNAVAILABLE S5_REPLAY_DIVERGED AWAITING_S5 MISSED_OPENING DECISION_TOO_LATE
    MARKET_READ_FAILED NO_DATED_CHAIN ANCHOR_INCOMPLETE LOCAL_FEED_GAP DELTA_UNAVAILABLE
    DIRECTIONAL_READ_UNAVAILABLE EXPIRY_READ_UNAVAILABLE EXPIRY_SEQUENCE_GAP EXPIRY_TICK_OVERFLOW
    OPEN_OR_PRIOR_CLOSE_MISSING INSUFFICIENT_RANK_OI OI_MISSING OI_STALE OI_CLOCK_SKEW
    UNUSABLE_BOOK UNVERIFIED_OI THETA_UNVERIFIED NO_CURRENT_MASTER PINNED_EXPIRY_CHANGED
    CAPTURE_READ_FAILED CAPTURE_UNAVAILABLE SHORTLIST_UNAVAILABLE ZERO_VOLUME
    OPTION_NOT_AVAILABLE SPOT_NOT_AVAILABLE UNKNOWN_VOLUME MASTER_UNAVAILABLE_AT_DISCOVERY
    OHLC_REQUEST_FAILED OHLC_TIMEOUT NO_TRADED_VOLUME OPTION_IDENTITY_MISMATCH
    OI_SOURCE_MISMATCH CHAIN_IDENTITY_MISMATCH
    NO_CURRENT_FUTURE_TRADES UNVERIFIED_QUIET_MINUTE CONFLICTING_FUTURE_WINDOW
""".split())


def category(reason):
    if reason in RESTRICTED:
        return "restricted"
    if reason in NO_SETUP:
        return "no_setup"
    if reason in GAPS or reason.startswith((
        "MISSING_", "STALE_", "INCOMPLETE_", "LATE_", "WRONG_", "INVALID_", "LOCAL_FIELD_",
        "BID_TAPE_", "CONFLICTING_TIMED_", "AMBIGUOUS_DATED_", "AMBIGUOUS_OPTION_",
    )):
        return "data_gaps"
    return "other"


def _priority(code):
    if code in ("WINDOW_BLOCKED", "OBSERVATION_WINDOW_CLOSED", "S5_COMPLETE"):
        return 3
    if code == "WATCHING":
        return 2
    return 0 if category(code) == "data_gaps" else 1


class Diagnostics:
    def __init__(self, session):
        self.session = session
        self.previous = {}
        self.gaps = {"strict": 0, MODE: 0}
        self.rows = {}
        self.last_sample = None
        self.has_s5 = False

    def _add(self, mode, strategy, when, reason, signals, variant=None):
        key = (strategy, mode, variant)
        if key not in self.rows:
            self.rows[key] = dict(
                mode=mode, strategy=strategy, checks=0, signals=0, data_gaps=0, no_setup=0,
                restricted=0, other=0, reasons=Counter(), last_ms=0,
                **({"variant": variant} if variant else {}),
            )
        row = self.rows[key]
        if when <= row["last_ms"] or reason == "AWAITING_5M":
            return
        row["checks"] += 1
        row["last_ms"] = when
        row["signals"] += signals
        if not signals:
            row[category(reason)] += 1
            row["reasons"][reason] += 1

    def s5_prefix(self, doc, cutoff):
        # The independent opening receipt can predate the entire shared observer.
        for step in doc["steps"]:
            when = step["packet"]["decision_ms"]
            if when > cutoff:
                break
            self.has_s5 = True
            events = step["events"]
            reason = events[-1]["reason"] if events else "WATCHING"
            self._add("strict", "S5", when, reason, sum(e["kind"] == "signal" for e in events))

    def observe(self, result, local):
        mode = MODE if local else "strict"
        minute, when = result["minute"], result["decision_ms"]
        if mode in self.previous:
            self.gaps[mode] += max(0, minute - self.previous[mode] - 1)
        self.previous[mode] = minute
        sample = result.get("evidence")
        if local and sample and self.session.at(0) <= stamp(sample.get("as_of_ms")) <= when:
            self.last_sample = sample
        signals = Counter(item["strategy"] for item in result["signals"])
        for name, status in result["strategies"].items():
            if name == "S5":
                if self.has_s5:
                    continue
            elif status["decision_ms"] != when:
                continue  # The preceding five-minute decision is still displayed.
            self._add(mode, name, status["decision_ms"], status["reason"], signals[name], status.get("variant"))

    def summary(self):
        rows = []
        for row in self.rows.values():
            if row["checks"]:
                counts = row["reasons"]
                top = min(counts, key=lambda code: (_priority(code), -counts[code], code), default=None)
                rows.append(dict(row, top_reason=top, top_count=counts[top]))
        return dict(rows=rows, gaps=self.gaps, last_sample=self.last_sample)
