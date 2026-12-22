"""S4 offline Black forward model. All currency values are paise per unit."""
from __future__ import annotations

import math

from .terms import require

RATE = 0.065
YEAR_SECONDS = 365 * 86400
IV_MIN, IV_MAX = 0.0001, 5.0


def _cdf(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def _price(forward, strike, years, sigma, sign):
    vol = sigma * math.sqrt(years)
    d1 = math.log(forward / strike) / vol + vol / 2
    value = math.exp(-RATE * years) * sign * (
        forward * _cdf(sign * d1) - strike * _cdf(sign * (d1 - vol))
    )
    return value, d1


def solve(forward, strike, years, premium, side, tick):
    """Invert one price inside strict bounds. Compare analytical and numerical decay."""
    require(side in ("CE", "PE") and all(
        isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
        for v in (forward, strike, years, premium, tick)
    ) and 300 < years * YEAR_SECONDS <= 86400, "INVALID_GREEK_INPUT")
    sign = 1 if side == "CE" else -1
    discount = math.exp(-RATE * years)
    lower = discount * max(0, sign * (forward - strike))
    upper = discount * (forward if sign > 0 else strike)
    require(lower < premium < upper, "PRICE_OUTSIDE_BOUNDS")
    lo, hi = IV_MIN, IV_MAX
    require(_price(forward, strike, years, lo, sign)[0] < premium
            < _price(forward, strike, years, hi, sign)[0], "IV_UNBRACKETED")
    # Bounded bisection keeps this offline study independent of numerical libraries.
    for _ in range(56):
        sigma = (lo + hi) / 2
        model, d1 = _price(forward, strike, years, sigma, sign)
        if abs(model - premium) <= 1e-8 and hi - lo <= 1e-9:
            break
        if model > premium:
            hi = sigma
        else:
            lo = sigma
    residual = abs(model - premium) / tick
    require(hi - lo <= 1e-9 and residual <= 1e-6, "IV_NOT_CONVERGED")
    density = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    vega = discount * forward * density * math.sqrt(years)
    require(vega >= 10 * tick, "INSUFFICIENT_VEGA")
    delta = discount * sign * _cdf(sign * d1)
    theta = (RATE * model - vega * sigma / (2 * years)) / 365
    dt = 1 / YEAR_SECONDS
    shorter = _price(forward, strike, years - dt, sigma, sign)[0]
    longer = _price(forward, strike, years + dt, sigma, sign)[0]
    numeric = (shorter - longer) / (2 * dt * 365)
    require(all(math.isfinite(v) for v in (sigma, delta, theta, numeric, vega, residual))
            and theta < 0 and math.isclose(theta, numeric, rel_tol=5e-5, abs_tol=1e-5),
            "THETA_UNVERIFIED")
    return dict(iv=sigma, forward_delta=delta, theta_paise_day=theta,
                vega_paise=vega, residual_ticks=residual)


def rank(atm_strike, atm, legs, years):
    """Use paired ATM parity and compare both OTM legs at a common forward."""
    require(math.isfinite(years) and 300 < years * YEAR_SECONDS <= 86400, "INVALID_GREEK_INPUT")
    discount = math.exp(-RATE * years)
    call, put = atm["CE"][1], atm["PE"][1]
    low = atm_strike + (call["bid_paise"] - put["ask_paise"]) / discount
    high = atm_strike + (call["ask_paise"] - put["bid_paise"]) / discount
    mid = (low + high) / 2
    require(0 < low <= mid <= high and math.isfinite(high), "INVALID_PARITY")
    # At each endpoint the corresponding C and P must be individually admissible.
    for forward, c, p in ((low, call["bid_paise"], put["ask_paise"]),
                          (high, call["ask_paise"], put["bid_paise"])):
        require(0 < c < discount * forward and 0 < p < discount * atm_strike,
                "ATM_PRICE_OUTSIDE_BOUNDS")
    # Equal ATM prices can still be impossible for the time left. The two
    # central IVs must independently reprice at the same parity-implied F.
    atm_iv = {side: solve(mid, atm_strike, years, (book["bid_paise"] + book["ask_paise"]) / 2,
                          side, term["tick_paise"])["iv"] for side, (term, book) in atm.items()}
    require(math.isclose(atm_iv["CE"], atm_iv["PE"], abs_tol=1e-8), "ATM_PARITY_MISMATCH")
    central, bounds = {}, {}
    for side, (term, book) in legs.items():
        strike, tick = term["strike_paise"], term["tick_paise"]
        bid, ask = book["bid_paise"], book["ask_paise"]
        central[side] = solve(mid, strike, years, (bid + ask) / 2, side, tick)
        decays = [-solve(f, strike, years, price, side, tick)["theta_paise_day"]
                  for f in (low, mid, high) for price in (bid, ask)]
        bounds[side] = [min(decays), max(decays)]
    side = min(central, key=lambda k: central[k]["theta_paise_day"])
    other = "PE" if side == "CE" else "CE"
    ratio = central[side]["theta_paise_day"] / central[other]["theta_paise_day"]
    conservative = bounds[side][0] / bounds[other][1]
    require(ratio >= 1.2 and conservative >= 1.2, "THETA_RANK_UNCERTAIN")
    return dict(side=side, ratio=ratio, conservative_ratio=conservative, legs=central,
                atm_iv=atm_iv, atm_strike_paise=atm_strike, forward_paise=mid,
                forward_range_paise=[low, high], years=years, rate=RATE)
