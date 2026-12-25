"""Replay S3 with original index clocks. Option OHLC is still a simulation."""
from app.option_engine.s3_spot import REGIME_SHA256, original_minutes, verify_regime
from app.option_engine.strategies import s3_pullback
from scripts import astra_s3_reversals as study

def original(db, s):
    start = study.CUTS[0] - s3_pullback.LOOKBACK
    stop = study.CUTS[-1] + 12
    docs = db.candles_1m.find(dict(instrument=s.symbol, ts={"$gte": s.at(start), "$lt": s.at(stop)}))
    return original_minutes(s, docs, start, stop)


def main():
    verify_regime(REGIME_SHA256)
    study.main(s3_pullback, __doc__, original)


if __name__ == "__main__":
    main()
