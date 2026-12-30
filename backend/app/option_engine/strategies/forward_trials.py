"""Closed-candle option research. Pure rules shared by the observer and the offline study."""


def _aggregate(rows):
    return dict(
        open=rows[0]["open"],
        high=max(r["high"] for r in rows),
        low=min(r["low"] for r in rows),
        close=rows[-1]["close"],
    )


def _range(spot):
    return _aggregate([spot[t] for t in range(556, 571)])


def _retest(s, m):
    box, bar = _range(s), _aggregate([s[i] for i in range(m - 4, m + 1)])
    prev = s[m - 5]["close"]
    if prev > box["high"] >= bar["low"] and bar["close"] > max(bar["open"], box["high"]):
        return "CE", "Opening range high retested and held on a bullish close."
    if prev < box["low"] <= bar["high"] and bar["close"] < min(bar["open"], box["low"]):
        return "PE", "Opening range low retested and held on a bearish close."


def _failed(s, m):
    box, last, prev = _range(s), s[m]["close"], s[m - 5]["close"]
    if box["low"] < last < box["high"]:
        if prev < box["low"]:
            return "CE", "Failed downside break. Price closed back inside the opening range."
        if prev > box["high"]:
            return "PE", "Failed upside break. Price closed back inside the opening range."


RULES = [
    dict(id="retest", label="Range retest", interval_minutes=5, symbols=["SENSEX"]),
    dict(id="failed", label="Range reversal", interval_minutes=5, symbols=["NIFTY"]),
]
_PATTERNS = {"retest": _retest, "failed": _failed}
_RISING = {"retest": ["SENSEX"], "failed": []}


def triggers(minute, spot, symbol):
    """One directional pattern at a time, using a complete session prefix."""
    if not 575 <= minute <= 870 or not all(i in spot for i in range(556, minute + 1)):
        return
    for rule in RULES:
        if symbol not in rule["symbols"] or minute % rule["interval_minutes"]:
            continue
        hit = _PATTERNS[rule["id"]](spot, minute)
        if hit:
            yield rule["id"], *hit


def nearest(terms, close):
    """Refuse a partial chain that only offers a distant strike."""
    if not terms:
        return None
    half_step = {"NIFTY": 2500, "SENSEX": 5000}.get(terms[0]["symbol"])
    strike = min((t["strike_paise"] for t in terms), key=lambda k: (abs(k - close), k))
    return strike if half_step and abs(strike - close) <= half_step else None


def signals(minute, spot, terms, options):
    if not terms or minute not in spot:
        return []
    close = spot[minute]["close"]
    symbol = terms[0]["symbol"]
    atm = nearest(terms, close)
    pair = [t for t in terms if t["strike_paise"] == atm]
    if (
        len(pair) != 2
        or {t["side"] for t in pair} != {"CE", "PE"}
        or any(t["symbol"] != symbol or t["expiry"] != pair[0]["expiry"] for t in pair)
    ):
        return []
    for t in pair:
        series = options.get(t["contract_key"], {})
        if any(i not in series or series[i]["volume"] <= 0 for i in range(minute - 4, minute + 1)):
            return []
    found = []
    for name, side, reason in triggers(minute, spot, symbol):
        term = next(t for t in pair if t["side"] == side)
        key, tick = term["contract_key"], term["tick_paise"]
        bars = options[key]
        premium = bars[minute]["close"]
        stop = ((premium * 4 + 5 * tick - 1) // (5 * tick)) * tick
        target = ((premium * 7 + 5 * tick - 1) // (5 * tick)) * tick
        if not 0 < stop < premium < target:
            continue
        if symbol in _RISING[name]:
            if premium <= bars[minute - 4]["open"]:
                continue
            reason += " The option also rose over five minutes."
        box = _range(spot)
        reason += f" First 15m range {box['low']/100:,.2f} to {box['high']/100:,.2f}."
        found.append(
            dict(
                rule_id=name,
                contract_key=key,
                side=side,
                reason=reason,
                spot=close,
                premium=premium,
                stop=stop,
                target=target,
            )
        )
    return found
