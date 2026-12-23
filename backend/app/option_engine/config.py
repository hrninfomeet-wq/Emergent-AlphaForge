"""Versioned research parameters. Activation is explicit and independent of S5 capture."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from app.instruments import INSTRUMENT_KEYS
from app.session_spec import OPTIONS, session_spec

LEGACY = "s5-dte0-close-v1"
VERSION = "s5-current-close-v2"
FLAG = "ALPHAFORGE_S5_CURRENT_OBSERVER"
READ_FLAG = "ALPHAFORGE_S5_CURRENT_READS"
CAPTURE_FLAG = "ALPHAFORGE_S5_CURRENT_CAPTURE"
AUDIT_FLAG = "ALPHAFORGE_ASTRA_AUDIT"
INDEX_FLAG = "ALPHAFORGE_S5_CURRENT_INDEX"
REPAIR_FLAG = "ALPHAFORGE_S5_OPEN_RETRY"
SHARED_FLAG = "ALPHAFORGE_ASTRA_OBSERVER"
SHARED_JOURNAL = "astra_strategy_observations"
COLLECTION = "option_engine_observations"
CAPTURES = "option_engine_current_inputs"
IST = timezone(timedelta(hours=5, minutes=30))
MINUTE = 60_000
OPEN = 9 * 60 + 15
DISCOVERY = OPEN + 2
DISCOVERY_END = (OPEN + 4) * MINUTE - 20_000  # relative to IST midnight, 09:18:40
REFERENCE = OPEN + 5
FIRST_SIGNAL = OPEN + 10
END = 14 * 60
GRACE_MS = 10_000
SIDES = ("CE", "PE")
MAX_PER_SIDE = 10


@dataclass(frozen=True)
class Study:
    segment: str
    band: tuple[int, int]  # paise, inclusive
    discovery_band: tuple[int, int]

    @property
    def midpoint(self) -> int:
        return sum(self.band) // 2


STUDIES = {
    "NIFTY": Study("NSE_FO", (5000, 7500), (2500, 12500)),
    "SENSEX": Study("BSE_FO", (13000, 22000), (6500, 35000)),
}


def enabled() -> bool:
    return os.getenv(FLAG) == "1"


def shared_enabled() -> bool:
    return os.getenv(SHARED_FLAG) == "1"


def local_enabled() -> bool:
    return shared_enabled() and os.getenv("ALPHAFORGE_ASTRA_LOCAL_WS") == "1"


def broad_coverage() -> bool:
    return local_enabled() and os.getenv("ALPHAFORGE_ASTRA_COVERAGE") == "1"


def timing_grace() -> bool:
    return local_enabled() and os.getenv("ALPHAFORGE_ASTRA_TIMING_GRACE") == "1"


def live_view() -> bool:
    return shared_enabled() and os.getenv("ALPHAFORGE_ASTRA_LIVE_VIEW") == "1"


def shadow_enabled() -> bool:
    return live_view() and os.getenv("ALPHAFORGE_ASTRA_SHADOW") == "1"


def chart_watch_enabled() -> bool:
    return live_view() and os.getenv("ALPHAFORGE_ASTRA_CHART_WATCH") == "1"


def tick_watch_enabled() -> bool:
    return chart_watch_enabled() and os.getenv("ALPHAFORGE_ASTRA_TICK_WATCH") == "1"


def market_inputs() -> bool:
    return shared_enabled() and os.getenv("ALPHAFORGE_ASTRA_MARKET_INPUTS") == "1"


def preopen_study() -> bool:
    return local_enabled() and market_inputs() and os.getenv("ALPHAFORGE_ASTRA_PREOPEN_STUDY") == "1"


def daily_enabled() -> bool:
    return preopen_study() and os.getenv("ALPHAFORGE_ASTRA_DAILY_PREP") == "1"


def expiry_books() -> bool:
    return shared_enabled() and os.getenv("ALPHAFORGE_ASTRA_BOOKS") == "1"


def pair_only() -> bool:
    # Frozen once at discovery. Existing standalone research stays reproducible.
    return shared_enabled() and os.getenv("ALPHAFORGE_S5_FULL_STRIP") != "1"


def readable() -> bool:
    default = enabled() or os.getenv("ALPHAFORGE_S5_DTE0_READS") == "1"
    return os.getenv(READ_FLAG, "1" if default else "0") == "1"


def capturing() -> bool:
    return enabled() and os.getenv(CAPTURE_FLAG) == "1"


def audit_enabled() -> bool:
    return enabled() and os.getenv(AUDIT_FLAG) == "1"


def capture_index() -> bool:
    return capturing() and os.getenv(INDEX_FLAG) == "1"


def opening_retry() -> bool:
    return capturing() and os.getenv(REPAIR_FLAG) == "1"


@dataclass(frozen=True)
class Session:
    symbol: str
    day: str
    version: str = VERSION

    def __post_init__(self):
        if (self.symbol not in STUDIES or self.version not in (VERSION, LEGACY)
                or date.fromisoformat(self.day).isoformat() != self.day):
            raise ValueError("Invalid observation session")

    @property
    def key(self) -> str:
        return f"{self.version}:{self.symbol}:{self.day}"

    @property
    def index_key(self) -> str:
        return INSTRUMENT_KEYS[self.symbol]

    @property
    def study(self) -> Study:
        return STUDIES[self.symbol]

    def at(self, minute: int) -> int:
        midnight = datetime.combine(date.fromisoformat(self.day), time.min, tzinfo=IST)
        return int(midnight.timestamp()) * 1000 + minute * MINUTE

    @property
    def regular(self) -> bool:
        # The study ends before the earliest regular expiry close. A short
        # session may report standard bounds with a reduced candle count.
        spec = session_spec(self.day, OPTIONS)
        return spec.expected_candles >= END - OPEN and spec.open_min == OPEN and spec.close_min >= END
