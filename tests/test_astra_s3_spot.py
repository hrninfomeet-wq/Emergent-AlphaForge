"""The 22 December boundary must remain frozen even after provider reconciliation."""
import pytest

from app.option_engine.config import Session, GRACE_MS
from app.option_engine.s3_spot import original_minutes
from app.option_engine.strategies import s3_pullback
from scripts.astra_s3_morning import bar

S = Session("NIFTY", "2026-12-22")
M = 680


def versions():
    # Level 25437.60, held DOWN. Equal original closes cannot form a pullback.
    docs = []
    for n, px in enumerate([25450.0]*13 + [25418.55]*11 + [25395.10]):
        end = S.at(M-24+n)
        row = dict(instrument=S.symbol, ts=end-60000, bar_end_ms=end,
                   available_ms=end+GRACE_MS, bar_revision=1, bar_source="upstox_ws_v3",
                   bar_status="final", open=px, high=px+1, low=px-1, close=px)
        if n in (14, 19):
            row.update(bar_history=[row.copy()], bar_revision=2, bar_source="upstox_intraday",
                       close=25418.45 if n==14 else 25418.75, available_ms=S.at(795)+12721)
        docs.append(row)
    return docs


def test_later_revision_cannot_create_a_pullback():
    docs = versions()
    rows = original_minutes(S, docs[::-1], M-25, M)
    assert len(rows) == 25 and rows[M-10]["close"] == rows[M-5]["close"] == 2541855
    assert rows[M-5]["revision"] == 1 and rows[M-5]["received_ms"] == S.at(M-5)+GRACE_MS
    assert s3_pullback.pattern(S, M, [rows[i] for i in sorted(rows)], S.at(M)+GRACE_MS) is None
    revised = [bar(S,M-24+i,S.index_key,tuple(round(d[k]*100) for k in ("open","high","low","close")))
               for i,d in enumerate(docs)]
    assert s3_pullback.pattern(S,M,revised,S.at(M)+GRACE_MS)["side"] == "PE"


@pytest.mark.parametrize("fault", ["early","late","missing","duplicate","pending","wrong","incomplete"])
def test_clock_gaps_never_use_a_later_version(fault):
    docs = versions()
    row = docs[14]["bar_history"][0]
    if fault == "early":
        row["available_ms"] = S.at(M-10)-1
    elif fault == "late":
        row["available_ms"] += 1
    elif fault == "missing":
        row.pop("available_ms")
    elif fault == "duplicate":
        docs.append(docs[14])
    elif fault == "pending":
        row["repair_pending_ms"] = S.at(M-10)+1
    elif fault == "wrong":
        docs[14]["instrument_key"] = "BSE_INDEX|SENSEX"
    else:
        row["bar_status"] = "partial"
    assert M-10 not in original_minutes(S, docs, M-25, M)


def test_status_compares_revisions_but_refuses_to_rewrite_shadow_history():
    from app.option_engine.s3_shadow import digest
    from scripts.astra_s3_status import audit

    docs = versions()
    key = digest(original_minutes(S, docs, M-25, M))
    cut = dict(minute=M, spot_hash=key)
    assert audit(S, docs, [cut])["differences"] == [dict(minute=M, original=None, revised="PE")]
    docs[14]["bar_history"][0]["close"] = 25418.45
    assert audit(S, docs, [cut])["counts"] == {"receipt_drift":1}
    assert cut == dict(minute=M, spot_hash=key)
