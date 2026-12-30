"""Causal coverage status for the research UI. Configuration is never a signal input."""

from . import future_windows, recovery_inputs, snapshot_rank
from .config import OPEN, capturing, daily_enabled, enabled, expiry_books, local_enabled, preopen_study
from .market import BOOKS
from .policy import WINDOWS
from .preopen_study import CASH_VARIANTS, CYCLE, DAILY_CASH
from .terms import stamp


async def readiness(db, s, expiry, cutoff, coverage, *, master_out=None):
    """Optionally collect dated terms for visible signal keys in the existing master read."""
    projection = {"expiry": 1, "known_ms": 1}
    terms = {"$cond": [{"$isArray": "$terms"}, "$terms", []]}
    rank_fallback = preopen_study() and future_windows.enabled() and cutoff < s.at(WINDOWS["S2"][1])
    if rank_fallback:
        # Count the complete dated listing, even before the first WS sample or when filtering visible keys.
        projection["listed"] = {"$size": terms}
    if master_out:
        projection["terms"] = {
            "$filter": {
                "input": terms,
                "as": "term",
                "cond": {"$in": ["$$term.contract_key", sorted(master_out)]},
            }
        }
    book = await db[BOOKS].find_one(
        {
            "_id": f"market-v1:{s.symbol}:{s.day}",
            "symbol": s.symbol,
            "session": s.day,
            "known_ms": {"$gte": s.at(0), "$lte": cutoff},
        },
        projection,
    )
    if book and (not expiry or expiry == book["expiry"]):
        master = "PREOPEN" if stamp(book["known_ms"]) <= s.at(OPEN) else "LATE"
        expiry = book["expiry"]
        if master_out:
            for term in book.get("terms") or []:
                key = term.get("contract_key") if isinstance(term, dict) else None
                if isinstance(key, str) and key in master_out:
                    master_out[key].append(term)
    else:
        master = "MISSING"
    proven = (
        await db.astra_directional_manifest.find_one(
            {
                "_id": f"{s.symbol}:{s.day}",
                "symbol": s.symbol,
                "session": s.day,
                "expiry": expiry,
                "schema": "astra-manifest-v1",
                # This is the max of two independently pinned clocks. A later
                # basket must not hide an earlier cycle when rewinding.
                "known_ms": {"$gte": s.at(0), "$lte": s.at(OPEN)},
            },
            {"cycle.known_ms": 1, "basket.known_ms": 1, "cycle.variant": 1, "basket.variant": 1},
        )
        if expiry and master == "PREOPEN"
        else None
    )

    def known(field):
        value = (proven or {}).get(field, {})
        return s.at(0) <= stamp(value.get("known_ms")) <= min(cutoff, s.at(OPEN))

    counts = coverage or {}
    status = dict(
        master=master,
        master_known_ms=stamp(book["known_ms"]) if master != "MISSING" else None,
        master_expiry=expiry if master != "MISSING" else None,
        cycle=known("cycle") and not proven["cycle"].get("variant"),
        basket=known("basket") and not proven["basket"].get("variant"),
        expiry_day=expiry == s.day,
        local=local_enabled(),
        oi_pairs=counts.get("oi_pairs", 0),
        subscribed=counts.get("subscribed", 0),
    )
    notes = []
    if preopen_study():
        status["preopen_cycle"] = known("cycle") and proven["cycle"].get("variant") == CYCLE
        status["fixed_cash"] = known("basket") and proven["basket"].get("variant") in CASH_VARIANTS
        if daily_enabled() or (status["fixed_cash"] and proven["basket"].get("variant") == DAILY_CASH):
            status["daily_cash"] = status["fixed_cash"] and proven["basket"].get("variant") == DAILY_CASH
        if status["preopen_cycle"]:
            notes.append("S2 uses the current expiry cycle, a complete OI ranking and live WebSocket "
                         "observations for OI changes.")
            if rank_fallback and book.get("listed", 0) > snapshot_rank.QUOTE_LIMIT:
                status["s2_quote_limit_exceeded"] = True
                notes.append(
                    f"S2 needs a complete chain for OI ranking. The {book['listed']} listed contracts "
                    f"exceed the backup quote limit of {snapshot_rank.QUOTE_LIMIT}. "
                    "Backup uses one dated option chain. Partial rankings are rejected."
                )
        if status["fixed_cash"]:
            notes.append(f"S6 study uses five fixed NSE listings of {s.symbol} companies. Strict weights remain separate.")
    if daily_enabled():
        from .daily import status as daily_status

        status["daily"] = await daily_status(db, s, cutoff)
        if not enabled():
            notes.append("S5 observer is disabled.")
        elif not capturing():
            notes.append("S5 opening capture is disabled. Only recorded warehouse inputs can qualify.")
        if expiry == s.day and not expiry_books():
            notes.append("S3 and S4 expiry book collection is disabled. Check independent quote coverage.")
        if status["daily"].get("master") == "MISSING_FRONT_FUTURE":
            notes.append("S1, S2 and S6 require the dated front future.")
    if master == "LATE":
        if recovery_inputs.enabled():
            notes.append("The late contract list blocks S2, S6 and strict S1. "
                         "Local S1 can resume at a later cut with verified history and live inputs.")
        else:
            notes.append("The contract list arrived after the open. S1, S2 and S6 require a pre-open list.")
    if master == "MISSING":
        notes.append("No matching contract list is retained for this time. A cleared cache cannot prove a missed download.")
    if not status["cycle"] and not status.get("preopen_cycle"):
        notes.append("S2 requires verified prior expiry and dated cycle history.")
    if not status["basket"] and not status.get("fixed_cash"):
        notes.append("S6 requires five adjusted constituents verified before the open.")
    if expiry and not status["expiry_day"]:
        notes.append("S3 and S4 require the current contract to expire today.")
    elif expiry and cutoff < s.at(840):
        notes.append("S3 and S4 start at 14:00 IST and require the 13:55 VIX observation.")
    if not coverage:
        notes.append("No sealed local field sample at this time.")
    else:
        if status["subscribed"] < counts["listed"]:
            notes.append("The feed covers part of the listed contracts. Existing consumers keep priority.")
        for side in (() if status.get("preopen_cycle") else ("ce", "pe")):
            if counts.get("oi_" + side, 0) < counts.get("listed_" + side, 0):
                notes.append(
                    "Incomplete " + side.upper() + " OI ranking. Missing contracts cannot be treated as zero."
                )
        if not counts.get("oi_pairs") and cutoff < s.at(870):
            notes.append("No uninterrupted 15-minute OI comparison at this cut.")
    return dict(status, notes=notes)
