"""Replay one fixed expiry pullback on the original midday S3 date and price inputs."""
import hashlib
from pathlib import Path

from app.option_engine import market_regime
from app.option_engine.strategies import s3_pullback
from app.option_engine.terms import require
from scripts import astra_s3_reversals as study

# Git blob 22c74d150ee40a5a3745bb39f78a895e785188e9, normalized for Windows checkouts.
REGIME_SHA256 = "695862bd337328433d401ec69c79f70307b1c3cad687a63840a8dadd4f51f21f"


def main():
    source = Path(market_regime.__file__).read_text(encoding="utf-8").encode()
    require(hashlib.sha256(source).hexdigest() == REGIME_SHA256, "REGIME_DRIFT")
    study.main(s3_pullback, __doc__)


if __name__ == "__main__":
    main()
