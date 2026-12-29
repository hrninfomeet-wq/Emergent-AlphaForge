"""Read-only public settlement check. Run from backend with python -m scripts.index_expiry_settlement."""
import argparse
import asyncio
import json

from app.option_backtest import replay_expiry_holding
from app.settlement import SEGMENTS, applies, cutoff_ms, now_ms
from app.settlement_store import archive_url, load_archive


async def main():
    parser = argparse.ArgumentParser(description="Value a hypothetical long held to index expiry. No database writes.")
    parser.add_argument("symbol", choices=sorted(SEGMENTS))
    parser.add_argument("expiry", help="Actual contract date in YYYY-MM-DD")
    parser.add_argument("side", choices=["CE", "PE"])
    parser.add_argument("strike", type=float)
    parser.add_argument("entry_premium", type=float, help="Assumed option entry per unit, in rupees")
    parser.add_argument("quantity", type=int, help="Number of units, not lots")
    args = parser.parse_args()
    if not applies(args.symbol, args.expiry) or now_ms() < cutoff_ms(args.expiry):
        parser.error("Expected a completed index session from 7 December 2026 onward")
    segment = SEGMENTS[args.symbol]
    records = await load_archive(segment, args.expiry)
    record = next((row for row in records if row["symbol"] == args.symbol), None)
    result = replay_expiry_holding(**vars(args), official=record, as_of_ms=now_ms())
    print(json.dumps(dict(result, scenario="hypothetical_long_to_expiry",
                          archive=archive_url(segment, args.expiry)), indent=2))
    if not record:
        raise SystemExit("No matching expiry in the official daily file")


if __name__ == "__main__":
    asyncio.run(main())
