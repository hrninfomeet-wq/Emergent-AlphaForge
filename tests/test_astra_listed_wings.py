"""Sparse strikes must not create invented pairs or disappear from the S2 rank."""

import gzip
from copy import deepcopy

import pytest

from app.option_engine.directional_data import frames
from app.option_engine.market import parse_master
from app.option_engine.strategies.directional import evaluate, listed_wings
from app.option_engine.terms import MissingEvidence
from tests.test_astra_directional import NIFTY as S, scenario
from tests.test_astra_directional_data import _cut


def catalogue(omit=None, reverse=False):
    rows = [
        "exchange,instrument_type,name,expiry,instrument_key,exchange_token,option_type,strike,tick_size,lot_size"
    ]
    lower, upper = 20000, 28700
    strikes = [
        12000,
        13000,
        14000,
        15000,
        16000,
        16500,
        17000,
        18000,
        19000,
        19500,
        *range(lower, upper + 1, 50),
        29000,
        30000,
        31000,
        31500,
        33000,
        34500,
    ]
    single = {12000, 13000, 14000, 17000, 31000, 34500}
    for k in strikes:
        for side in ("CE", "PE"):
            if k in single and (side == "PE") != ((k < lower) ^ reverse):
                continue
            if (k, side) == omit:
                continue
            n = len(rows)
            rows.append(f"NSE_FO,OPTIDX,NIFTY,{S.day},NSE_FO|{n},{n},{side},{k},0.05,65")
    return gzip.compress("\n".join(rows).encode())


def test_parse_complete_single_sided_outer_listings_and_reject_unpaired_core():
    parsed = parse_master(S, catalogue(), S.at(550))
    terms = parsed["terms"]
    assert len(terms) == 376
    assert sum(t["side"] == "PE" for t in terms) == 189
    assert len(parsed["listed_wings_v1"]) == 6
    assert listed_wings(list(reversed(terms))) == parsed["listed_wings_v1"]
    for invalid in (catalogue((24000, "CE")), catalogue((20000, "PE")), catalogue(reverse=True)):
        with pytest.raises(MissingEvidence, match="INCOMPLETE_EXPIRY_MASTER"):
            parse_master(S, invalid, S.at(550))


@pytest.mark.asyncio
async def test_rank_includes_all_attested_wings_no_synthetic_other_side():
    m, f = scenario("S2", S)[-1]
    cut = _cut(S, m, f)
    center = cut.terms[0]["strike"]
    chain = cut.chain.return_value
    for i, offset in enumerate((-3, 3, -12, -8, 8, 12, 16)):
        strike = center + offset * f["strike_step"]
        quoted = {"strike": strike}
        for j, side in enumerate(("CE", "PE")):
            if (offset < -3 and side == "CE") or (offset > 3 and side == "PE"):
                continue
            token = f"NSE_FO|{900+i*2+j}"
            key = token + "|" + S.day
            cut.terms.append(dict(cut.terms[j], instrument_key=token, contract_key=key, strike=strike))
            quoted[side.lower()] = dict(
                instrument_key=token, oi_updated_ms=cut.end, oi=5000 if abs(offset) > 3 else 10
            )
        chain["strikes"].append(quoted)
        chain["strike_count"] += 1
    # A sparse chain cannot grant this exception. The full public master must identify its singletons.
    assert (await frames(cut, {}))["S2"] == "INCOMPLETE_LADDER"
    cut.listed_wings = listed_wings(cut.terms)
    frame = (await frames(cut, {}))["S2"]
    assert len(frame["terms"]) == 19 and len(frame["listed_wings_v1"]) == 5
    state = evaluate("S2", S, m, S.day, frame, {})
    assert state["reason"] == "OUTSIDE_TOP_THREE"
    assert set(state["top_three"]) <= set(frame["listed_wings_v1"])
    missing = deepcopy(frame)
    del missing["oi"]["current"][state["top_three"][0]]
    assert evaluate("S2", S, m, S.day, missing, {})["reason"] == "OI_MISSING"
    frame["listed_wings_v1"].pop()
    assert evaluate("S2", S, m, S.day, frame, {})["reason"] == "INCOMPLETE_LADDER"
