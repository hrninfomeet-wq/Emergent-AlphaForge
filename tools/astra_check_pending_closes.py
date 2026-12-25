"""Host-only clock replay, including deferred writes if a feed frame leads local time.

Run the same arguments as scripts.astra_candle_clock_check, with backend on
PYTHONPATH. Only this standalone diagnostic process sees the simulated clock.
"""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from app import live_candle_roller
from scripts import astra_candle_clock_check as check


class ArrivalClockRoller(live_candle_roller.LiveCandleRoller):
    async def _handle_tick(self, tick):
        # In the live loop the next arrival gives pending writes a chance
        # to complete before this event is processed. No sleep or DB writes.
        def seconds():
            return tick["ingest_ts"] / 1000

        clock = SimpleNamespace(time=seconds, monotonic=seconds)
        with patch.object(live_candle_roller, "time", clock):
            await self._retry_pending()
            await super()._handle_tick(tick)


if __name__ == "__main__":
    with patch.object(check, "LiveCandleRoller", ArrivalClockRoller):
        asyncio.run(check.main())
