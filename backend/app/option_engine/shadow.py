"""P1. Deterministic research decisions. No portfolio, broker, network or persistence."""

from . import policy
from .config import GRACE_MS, MINUTE, SIDES
from .strategies.expiry import START
from .terms import MissingEvidence, require

VERSION = "astra-shadow-v1"
DEFAULT = policy.settings({"enabled": list(policy.ARMS)})


def _regime(s, expiry, minute, now, evidence, previous):
    if minute % 5:
        if previous and previous["minute"] <= minute < previous["minute"] + 5:
            return previous, None
        return {}, "NO_FRESH_REGIME"
    row = evidence.get("market")
    if not row:
        return {}, evidence.get("issue", "MISSING_REGIME")
    try:
        require(row.get("session") == s.day and row["minute"] == minute, "WRONG_REGIME_SESSION")
        require(row["received_ms"] - 5000 <= row["vix_ms"] <= row["received_ms"], "STALE_VIX")
        old = previous.get("evidence", {})
        if old.get("basket") != row.get("basket"):
            previous, old = {}, {}
        view = policy.classify(s, expiry, minute, now, row, previous)
        require(view, "STALE_REGIME")
        flags = view["flags"]
        if "GAP_EXHAUSTION" in flags:
            flags.append("GAP_UP" if row["gap_bps"] > 0 else "GAP_DOWN")
        if old.get("minute") == minute - 5:
            if row["pair"] == old["pair"]:
                if row["pair_paise"] > old["pair_paise"] and view["above"]:
                    flags.append("STRADDLE_EXPANSION")
                if row["pair_paise"] < old["pair_paise"] and not view["above"]:
                    flags.append("STRADDLE_CONTRACTION")
            # A futures price/OI relationship is a proxy, never proof of trader intent.
            if (old.get("future_key") and old["future_key"] == row.get("future_key")
                    and all(type(x.get("oi")) is int and x["oi"] > 0
                            and type(x.get("oi_ms")) is int
                            and s.at(x["minute"]) - 5000 <= x["oi_ms"] <= x["received_ms"]
                            for x in (row, old)) and row["oi"] < old["oi"]):
                if row["future_close"] > old["future_close"]:
                    flags.append("SHORT_COVERING_PROXY")
                elif row["future_close"] < old["future_close"]:
                    flags.append("LONG_UNWINDING_PROXY")
        return view, None
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as exc:
        return {}, str(exc) if isinstance(exc, MissingEvidence) else "INVALID_REGIME"


def decide(s, previous, raw, evidence, *, cfg=DEFAULT):
    """One source and pinned expiry per lane. Never fuse strict and local candidates."""
    minute, now, expiry = raw["minute"], raw["decision_ms"], raw["expiry"]
    require(s.at(minute) + GRACE_MS <= now < s.at(minute + 1)
            and minute > previous.get("minute", -1), "SHADOW_CLOCK")
    require(not previous.get("expiry") or expiry == previous["expiry"], "SHADOW_EXPIRY_CHANGED")
    continuous = previous.get("minute") == minute - 1 and previous.get("expiry") == expiry
    old = previous if continuous else {}
    regime, issue = _regime(s, expiry, minute, now, evidence, old.get("regime", {}))
    # The expiry family can have its own proven opening, even without a cash basket.
    freeze = evidence.get("opening") if minute == START else old.get("opening")
    vix = evidence.get("expiry_vix")
    expiry_view = {}
    sources = set(evidence.get("expiry_sources", ())).intersection(freeze or {})
    if (expiry == s.day and minute >= START and sources and vix
            and type(vix["bps"]) is int
            and s.at(minute) - 5000 <= vix["ts"] <= vix["received_ms"] <= now
            and now - vix["ts"] <= 5000 and 0 < vix["bps"]):
        flags = ["COMPRESSED_EXPIRY_PM"] if vix["bps"] <= 1550 else ["EXPIRY_VIX_VETO"]
        expiry_view = dict(flags=flags, vix=vix["bps"])

    cooldowns = dict(previous.get("cooldowns", {}))
    offers = sorted(raw["signals"], key=lambda x: x["signal_id"])
    require(len({o["signal_id"] for o in offers}) == len(offers), "DUPLICATE_SIGNAL")
    for o in offers:
        require(o["strategy"] in policy.ARMS and o["side"] in SIDES and expiry
                and o["contract_key"].startswith(s.study.segment + "|")
                and o["contract_key"].endswith("|" + expiry)
                and s.at(minute) <= o["decision_ms"] <= now, "INVALID_SHADOW_OFFER")

    def restriction(name):
        view = expiry_view if name in ("S3", "S4") else regime
        blocked = policy.blocked(name, minute, cfg, view)
        if blocked:
            return blocked
        if name in ("S3", "S4"):
            if expiry != s.day:
                return "NOT_EXPIRY_DAY"
            if not expiry_view or name not in sources:
                return "MISSING_EXPIRY_CONTEXT"
        elif issue:
            return issue
        if name in cooldowns and now < cooldowns[name]:
            return "SHADOW_COOLDOWN"

    def gate(o):
        return restriction(o["strategy"]) or evidence.get("liquidity", {}).get(o["signal_id"], "BOOK_UNAVAILABLE")

    active, winner, rejected = policy.select(offers, minute, cfg, regime, gate, expiry_regime=expiry_view)
    eligibility = {}
    for name in raw.get("strategies", policy.ARMS):
        view = expiry_view if name in ("S3", "S4") else active
        eligibility[name] = {side: restriction(name) or policy.veto(name, side, minute, cfg, view)
                             or "REGIME_ELIGIBLE" for side in SIDES}
    reasons = {o["signal_id"]: reason for o, reason in rejected}
    if winner:
        reasons[winner["signal_id"]] = "WOULD_SELECT"
        cooldowns[winner["strategy"]] = now + cfg["cooldown_min"] * MINUTE
    flags = active.get("flags", []) + expiry_view.get("flags", [])
    decisions = [dict(signal_id=o["signal_id"], strategy=o["strategy"], side=o["side"],
                      contract_key=o["contract_key"], source_ms=o["decision_ms"],
                      reason=reasons[o["signal_id"]],
                      **({"variant": o["variant"]} if o.get("variant") else {})) for o in offers]
    state = dict(minute=minute, expiry=expiry, regime=regime, opening=freeze, cooldowns=cooldowns)
    # Squeeze confirmation applies to this decision only, never to the next minute.
    result = dict(minute=minute, decision_ms=now, expiry=expiry, flags=flags,
                  issue=issue, gap=bool(previous and not continuous), decisions=decisions, eligibility=eligibility,
                  market_ms=regime.get("evidence", {}).get("received_ms"),
                  basket_variant=regime.get("evidence", {}).get("basket_variant"),
                  expiry_ready=bool(expiry_view and "COMPRESSED_EXPIRY_PM" in expiry_view["flags"]),
                  selected_id=winner["signal_id"] if winner else None)
    return state, result
