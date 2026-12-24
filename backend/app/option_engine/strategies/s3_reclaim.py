"""Shadow-only S3 close research with bounded, point-in-time contract histories.

Pass watched(previous) to expiry_data._frame before each cut. Store the returned
state in memory only, scoped to this session. Do not route candidates to orders.
"""
from . import expiry
from ..config import MINUTE, SIDES
from ..terms import MissingEvidence, require

VERSION = "s3-reclaim-v2"
# Leave two slots for pinned contracts outside the seven nearest OTM ranks.
# MarketCut.option_bars accepts at most 16 keys per read.
MAX_PER_SIDE = 7


def watched(previous):
    """Exactly the contracts chosen at the previous cut for observation now."""
    return set((previous or {}).get("watch", {}))


def _select(terms, spot, pair):
    # Match the scanner's proximity ordering, without using future prices.
    watch = {t["contract_key"]: t for t in pair.values()}
    for side in SIDES:
        sign = 1 if side == "CE" else -1
        otm = (t for t in terms.values()
               if t["side"] == side and sign * (t["strike_paise"] - spot) > 0)
        for term in sorted(otm, key=lambda t: abs(t["strike_paise"] - spot))[:MAX_PER_SIDE]:
            watch[term["contract_key"]] = term
    return watch


def _advance(s, minute, frame, previous, state):
    """Never borrow a different strike's history, even at a refresh boundary."""
    terms, _ = expiry._master(s, frame, s.at(minute))
    watch = _select(terms, frame["spot_paise"], state["pair"])
    cache = {}
    end = s.at(minute)
    for key, term in watch.items():
        if previous.get("watch", {}).get(key) != term:
            continue
        history = previous["cache"].get(key, {})
        if history and history["bars"][-1]["end_ms"] != end - MINUTE:
            continue
        if state["reason"] != "PAIR_PINNED" and term == state["pair"][term["side"]]:
            # The existing reducer already checked and consumed this exact bar.
            cache[key] = state["history"][term["side"]]
            continue
        try:
            cache[key] = expiry._observe(term, frame["bars"].get(key), end, frame["received_ms"], history)
        except (MissingEvidence, AttributeError, TypeError, KeyError, ArithmeticError):
            # Missing/invalid observations reset only this contract's continuous run.
            continue
    history = {side: cache.get(term["contract_key"], {}) for side, term in state["pair"].items()}
    return dict(state, version=VERSION, watch=watch, cache=cache, history=history)


def _reclaim(frame, previous, state):
    """Last confirmed swing high followed by a confirmed pullback, then a fresh cross."""
    signals = []
    for side, other in (("CE", "PE"), ("PE", "CE")):
        old = previous["history"][side]
        pivots = old.get("pivots", [])[-2:]
        if [p["kind"] for p in pivots] != ["high", "low"]:
            continue
        high, low = (p["price"] for p in pivots)
        target = state["history"][side]
        bar, volume = target["bars"][-1], target["prior_volume"]
        if (volume and old["bars"][-1]["close"] <= high < bar["close"]
                and bar["volume"] * 20 >= 2 * volume
                and expiry._opposite(state["history"][other])):
            term = state["pair"][side]
            book = frame["books"][term["contract_key"]]
            signals.append((expiry._candidate(term, book, 65, low - 100), low - 100))
    require(len(signals) <= 1, "AMBIGUOUS_EXPIRY_BREAK")
    if not signals:
        return dict(state, reason="NO_SWING_RECLAIM")
    candidate, stop = signals[0]
    return dict(state, candidate=candidate, swing_stop_paise=stop, reason="SWING_RECLAIM")


def evaluate(session, minute, frame, previous):
    """One close cut. Strict comparator and challenger are distinct, never combined."""
    previous = previous or {}
    try:
        require(frame["variant"] == "close" and frame.get("position") is None, "CLOSE_RESEARCH_ONLY")
        if minute != expiry.START:
            require(previous.get("version") == VERSION, "RECLAIM_STATE_MISSING")
            for side, term in previous["pair"].items():
                key = term["contract_key"]
                history = previous["cache"].get(key, {})
                require(previous["watch"][key] == term and previous["history"][side] == history
                        and (not history or history["bars"][-1]["end_ms"] == session.at(minute - 1)),
                        "RECLAIM_HISTORY_MISMATCH")
        else:
            require(not previous, "DUPLICATE_OPENING")
        # Reuse the unchanged scanner, dated master, VIX, book and timing checks.
        state = expiry.evaluate("S3", session, minute, session.day, frame, previous)
        if "pair" not in state:
            return state
        state = _advance(session, minute, frame, previous, state)
        if state["reason"] not in {"VOLUME_CLOSE", "NO_CONFIRMED_RECLAIM"}:
            return state
        state["strict_reason"] = state["reason"]
        if "candidate" in state:
            state["strict_candidate"] = state.pop("candidate")
            state["strict_stop_paise"] = state.pop("swing_stop_paise")
        try:
            return _reclaim(frame, previous, state)
        except MissingEvidence as exc:
            return dict(state, reason=str(exc))
    except MissingEvidence as exc:
        return dict(reason=str(exc))
    except (AttributeError, KeyError, IndexError, TypeError, ArithmeticError, ValueError):
        return dict(reason="INVALID_RECLAIM_EVIDENCE")
