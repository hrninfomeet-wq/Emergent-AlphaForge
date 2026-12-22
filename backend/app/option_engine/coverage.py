"""Cursor-bounded diagnostics for the isolated current-expiry batches only."""
from collections import Counter

from .capture import PLAN, checked_receipt
from .config import CAPTURES, END, GRACE_MS, MINUTE, REFERENCE
from .evidence import option_bar
from .terms import MissingEvidence, require, stamp


def summarize(s, cutoff, documents):
    last = min(END - 1, (cutoff - GRACE_MS - s.at(0)) // MINUTE)
    out = dict(symbol=s.symbol, session=s.day, through_ms=cutoff, expiry=None, slots=0, complete=0,
               expected=0, valid=0, gaps=[], recovered=0, opening=[], issues={})
    if last < REFERENCE:
        return dict(out, status="BEFORE_OPENING_CUT")
    docs = {d["_id"]: d for d in documents if 0 < stamp(d.get("sealed_ms")) <= cutoff}

    def get(slot):
        return checked_receipt(docs.get(f"{s.key}:{slot}"), s, slot)

    try:
        plan = get(PLAN)["universe"]
    except MissingEvidence as exc:
        return dict(out, status=str(exc))
    terms = {c["contract_key"]: c for c in plan["contracts"]}
    require(0 < len(terms) == len(plan["contracts"]) <= 20, "INVALID_FROZEN_LIST")
    out.update(expiry=plan["expiry"], slots=last - REFERENCE + 1)
    out["expected"] = len(terms) * out["slots"]
    issues = Counter()
    in_gap = False
    for minute in range(REFERENCE, last + 1):
        end = s.at(minute)
        rows, failed, attempts = {}, {}, []
        try:
            doc = get(minute)
            require(doc["expiry"] == plan["expiry"] and doc["dte"] == plan["dte"], "WRONG_CAPTURE_SCOPE")
            rows = {r["contract_key"]: r for r in doc["rows"]}
            require(len(rows) == len(doc["rows"]) and rows.keys() <= terms.keys(), "AMBIGUOUS_OPTION_MINUTE")
            attempts = doc["attempts"]
            for key, term in terms.items():
                if key not in rows:
                    failed[key] = doc["coverage"]["issues"].get(key, "MISSING_TOKEN")
                    continue
                row = rows[key]
                try:
                    require(end <= stamp(row.get("requested_ms")) <= stamp(row["last_retrieved_at"])
                            <= doc["sealed_ms"], "OUTSIDE_RECEIPT_WINDOW")
                    option_bar(s, term, row, end-MINUTE, end+GRACE_MS)
                except MissingEvidence as exc:
                    failed[key] = str(exc)
        except MissingEvidence as exc:
            rows = {}
            failed = dict.fromkeys(terms, str(exc))
        if minute == REFERENCE:
            for key, term in terms.items():
                history = [dict(requested_ms=a.get("requested_ms"), received_ms=a.get("received_ms"),
                                bar_ms=a.get("observed_bar_ms", {}).get(key),
                                reason=a.get("error") or a.get("issues", {}).get(key))
                           for a in attempts if term["instrument_key"] in a["keys"]]
                out["opening"].append(dict(contract_key=key, side=term["side"], strike=term["strike"],
                    bar_ms=end-MINUTE, deadline_ms=end+GRACE_MS, attempts=history,
                    received_ms=rows.get(key, {}).get("last_retrieved_at"), reason=failed.get(key, "VALID")))
        out["valid"] += len(terms)-len(failed)
        if failed:
            issues.update(failed.values())
            if not in_gap:
                out["gaps"].append(dict(first_bar_ms=end-MINUTE, restored_ms=None, missing=0))
            out["gaps"][-1].update(last_bar_ms=end-MINUTE, missing=out["gaps"][-1]["missing"]+len(failed))
            in_gap = True
        else:
            out["complete"] += 1
            if in_gap:
                out["gaps"][-1]["restored_ms"] = doc["sealed_ms"]
                out["recovered"] += 1
                in_gap = False
    return dict(out, issues=dict(issues), status="GAP" if in_gap else "RECOVERED" if issues else "COMPLETE")


async def load_coverage(db, s, cutoff):
    slots = [PLAN, *range(REFERENCE, min(END, (cutoff-GRACE_MS-s.at(0)) // MINUTE + 1))]
    keys = [f"{s.key}:{slot}" for slot in slots]
    docs = await db[CAPTURES].find({"_id":{"$in": keys}}).to_list(length=len(keys))
    return summarize(s, cutoff, docs)
