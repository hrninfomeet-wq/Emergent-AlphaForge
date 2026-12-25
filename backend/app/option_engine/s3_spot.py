"""Index inputs shared by the midday S3 observer and point-in-time replay."""
import hashlib
from pathlib import Path

from app.candle_versions import asof_candle
from . import market_regime
from .config import GRACE_MS, MINUTE
from .market import _minute
from .terms import MissingEvidence, require, stamp

# Git blob 22c74d150ee40a5a3745bb39f78a895e785188e9. Normalize checkout line endings.
REGIME_SHA256 = "695862bd337328433d401ec69c79f70307b1c3cad687a63840a8dadd4f51f21f"


def verify_regime(expected=REGIME_SHA256):
    source = Path(market_regime.__file__).read_text(encoding="utf-8").encode()
    require(hashlib.sha256(source).hexdigest() == expected, "REGIME_DRIFT")


def original_minutes(s, docs, start, stop):
    """Prices available at each minute's own deadline. Missing and ambiguous stay missing."""
    seen, result = set(), {}
    for doc in docs:
        ts = stamp(doc.get("ts"))
        i, offset = divmod(ts - s.at(0), MINUTE)
        end, m = ts + MINUTE, i + 1
        if offset or not start < m <= stop:
            continue
        if ts in seen:
            result.pop(m, None)
            continue
        seen.add(ts)
        row = asof_candle(doc, end + GRACE_MS)
        if not (row and row.get("instrument") == s.symbol and row.get("bar_status") == "final"
                and doc.get("instrument_key", s.index_key) == s.index_key
                and stamp(doc.get("bar_end_ts", end)) == stamp(row.get("bar_end_ms", end)) == end
                and end <= stamp(row.get("available_ms")) <= end + GRACE_MS):
            continue
        try:
            minute = _minute(s.index_key, row, end, stamp(row["available_ms"]))
        except MissingEvidence:
            continue
        result[m] = dict(minute, revision=row.get("bar_revision"), source=row.get("bar_source"))
    return result
