"""Versioned offline settings and admission policy. Price inputs use integer paise."""

from __future__ import annotations

import math
from datetime import time

from .terms import require

VERSION = "astra-replay-v1"
ARMS = ("S1", "S2", "S3", "S4", "S5", "S6")
PRIORITY = ("S3", "S2", "S6", "S1", "S5", "S4")
WINDOWS = {
    "S1": (575, 885),
    "S2": (585, 870),
    "S3": (840, 900),
    "S4": (840, 890),
    "S5": (565, 840),
    "S6": (585, 855),
}
DEFAULTS = dict(
    enabled=["S5"],
    capital=500000,
    risk_pct=1,
    daily_loss_pct=3,
    max_positions=2,
    cooldown_min=15,
    slippage_ticks=1,
    delay_ms=250,
    brokerage=20,
    max_spread_pct=3,
    dead_zone=True,
    no_entry=[["09:15", "09:25"], ["15:00", "15:30"]],
)
LIMITS = dict(
    capital=(1, 1_000_000_000),
    risk_pct=(0.01, 100),
    daily_loss_pct=(0.01, 100),
    max_positions=(1, 2),
    cooldown_min=(0, 375),
    slippage_ticks=(0, 100),
    delay_ms=(1, 3000),
    brokerage=(0, 5000),
    max_spread_pct=(0.01, 10),
)


def minute_of(text):
    require(isinstance(text, str) and len(text) == 5 and text[2] == ":", "INVALID_TIME")
    t = time.fromisoformat(text)
    return t.hour * 60 + t.minute


def settings(patch=None, base=None):
    patch = {} if patch is None else patch
    require(isinstance(patch, dict) and patch.keys() <= DEFAULTS.keys() | {"priority"}, "INVALID_SETTINGS")
    cfg = {**(base or DEFAULTS), **patch}
    # Preserve the configuration digest of archives without an explicit ordering.
    if "priority" in cfg:
        order = cfg["priority"]
        require(isinstance(order, list) and len(order) == len(ARMS)
                and all(name in order for name in ARMS), "INVALID_PRIORITY")
        cfg["priority"] = list(order)
    arms = cfg["enabled"]
    require(
        isinstance(arms, list) and all(a in ARMS for a in arms) and len(set(arms)) == len(arms),
        "INVALID_STRATEGY",
    )
    cfg["enabled"] = sorted(arms)
    for key, (lo, hi) in LIMITS.items():
        value = cfg[key]
        require(
            type(value) in (float, int) and lo <= value <= hi and math.isfinite(value),
            "INVALID_" + key.upper(),
        )
        if key in ("max_positions", "slippage_ticks", "cooldown_min", "delay_ms"):
            require(type(value) is int, "INTEGER_REQUIRED")
    require(
        type(cfg["dead_zone"]) is bool and type(cfg["no_entry"]) is list and len(cfg["no_entry"]) <= 12,
        "INVALID_WINDOWS",
    )
    for pair in cfg["no_entry"]:
        require(
            isinstance(pair, list) and len(pair) == 2 and minute_of(pair[0]) < minute_of(pair[1]),
            "INVALID_WINDOW",
        )
    return cfg


def blocked(name, minute, cfg, regime):
    if name not in cfg["enabled"]:
        return "DISABLED"
    low, high = WINDOWS[name]
    if not low <= minute < high or any(minute_of(a) <= minute < minute_of(b) for a, b in cfg["no_entry"]):
        return "ENTRY_WINDOW"
    if (
        name in ("S1", "S2", "S6")
        and cfg["dead_zone"]
        and 720 <= minute < 810
        and not regime.get("midday_override")
    ):
        return "MIDDAY"
    return None


def classify(s, expiry, minute, now, row, previous):
    """An explicit five-minute input cut. Never carry a future or stale regime into a new bar."""
    if not isinstance(row, dict):
        return {}
    end = row.get("minute")
    if (
        type(end) is not int
        or end % 5
        or not end <= minute < end + 5
        or row.get("symbol") != s.symbol
        or row.get("expiry") != expiry
        or type(row.get("received_ms")) is not int
        or not s.at(end) <= row["received_ms"] <= min(now, s.at(end) + 10000)
    ):
        return {}
    if previous and end == previous["minute"]:
        return previous if previous["evidence"] == row else {}

    def number(key, lo, hi):
        x = row.get(key)
        require(type(x) is int and lo <= x <= hi, "INVALID_REGIME_INPUT")
        return x

    vix = number("vix_bps", 1, 100000)
    gap = abs(number("gap_bps", -10000, 10000))
    span = number("range_bps", 0, 10000)
    breadth = number("above", 0, 5)
    require(
        row.get("members") == 5 and type(row.get("pair")) is str and 0 < len(row["pair"]) < 180,
        "INCOMPLETE_REGIME",
    )
    above = number("pair_paise", 1, 10**10) > number("reference_paise", 1, 10**10)
    twice = bool(
        above
        and previous
        and previous["above"]
        and previous["minute"] == end - 5
        and row["pair"] == previous["evidence"]["pair"]
    )
    flags = []
    if not above and vix <= 1550 and span <= 50:
        flags.append("RANGE_THETA_BLEED")
    if twice and (breadth >= 4 or breadth <= 1):
        flags.append("TREND_EXPANSION")
    if gap > 75 and end < 615:
        flags.append("GAP_EXHAUSTION")
    if expiry == s.day and end >= 835 and vix <= 1550:
        limit = 90 if s.symbol == "NIFTY" else 100
        if (
            type(row.get("frozen_range_bps")) is int
            and 0 <= row["frozen_range_bps"] <= limit
            and type(row.get("frozen_ms")) is int
            and s.at(835) <= row["frozen_ms"] <= min(now, s.at(835) + 10000)
        ):
            flags.append("COMPRESSED_EXPIRY_PM")
    if vix > 2000:
        flags.append("HIGH_VIX_EVENT")
    volume = row.get("future_volume_bps")
    return dict(
        minute=end,
        above=above,
        vix=vix,
        gap=gap,
        breadth=breadth,
        evidence=row,
        midday_override=twice and type(volume) is int and volume >= 18000,
        flags=flags,
    )


def veto(name, side, minute, cfg, regime):
    gate = blocked(name, minute, cfg, regime)
    if gate:
        return gate
    if not regime:
        return "UNKNOWN_INPUT"
    flags = regime["flags"]
    if "HIGH_VIX_EVENT" in flags and name not in ("S2", "S5"):
        return "HIGH_VIX_VETO"
    if name in ("S3", "S4"):
        return None if "COMPRESSED_EXPIRY_PM" in flags else "EXPIRY_GATE"
    if name == "S5" and regime["gap"] > 75:
        return "GAP_VETO"
    if name == "S1" and "GAP_EXHAUSTION" in flags:
        return "GAP_DELAY"
    if "RANGE_THETA_BLEED" in flags:
        return "RANGE_VETO"
    if name == "S6":
        return "TREND_VETO" if "TREND_EXPANSION" in flags else None
    if name == "S2" or side in regime.get("squeeze", ()):
        return None
    if "TREND_EXPANSION" not in flags:
        return "NO_REGIME"
    return None if side == ("CE" if regime["breadth"] >= 4 else "PE") else "DIRECTION_VETO"


def arbitrate(offers, regime, priority=PRIORITY):
    """Return winner and a reason for every suppressed research observation."""
    sides = {o["side"] for o in offers}
    allowed = sides
    if len(sides) > 1:
        breadth = regime.get("breadth")
        allowed = {"CE"} if breadth in (4, 5) else {"PE"} if breadth in (0, 1, 2) else set()
    eligible = [o for o in offers if o["side"] in allowed]
    eligible.sort(key=lambda o: (priority.index(o["strategy"]), o["contract_key"]))
    winner = eligible[0] if eligible else None
    return winner, [
        (o, "BREADTH_CONFLICT" if o["side"] not in allowed else "SAME_SIDE_CONFIRMATION")
        for o in offers
        if o is not winner
    ]


def select(offers, minute, cfg, regime, evidence_gate, *, expiry_regime=None):
    """One deterministic ranking policy. Data validity precedes strategy confirmation."""
    checks = [(offer, evidence_gate(offer)) for offer in offers]
    squeezes = [o["side"] for o, issue in checks if o["strategy"] == "S2" and not issue
                and not veto("S2", o["side"], minute, cfg, regime)]
    if regime and squeezes:
        regime = dict(regime, squeeze=squeezes, flags=regime["flags"] + ["SHORT_COVERING_SQUEEZE"])
    eligible, rejected = [], []
    for offer, issue in checks:
        name = offer["strategy"]
        view = expiry_regime if name in ("S3", "S4") and expiry_regime is not None else regime
        reason = issue or veto(name, offer["side"], minute, cfg, view)
        if reason:
            rejected.append((offer, reason))
        else:
            eligible.append(offer)
    winner, suppressed = arbitrate(eligible, regime, cfg.get("priority", PRIORITY))
    return regime, winner, rejected + suppressed
