"""Causal index spot setups shared by chart research and warehouse replay."""
from datetime import datetime
from math import isfinite

from app.chart_data import IST
from app.session_spec import session_spec


STRATEGIES = {
    'nifty_trend_retest': ('NIFTY', 'NIFTY trend continuation retest (research)'),
    'sensex_sweep_reclaim': ('SENSEX', 'SENSEX liquidity sweep reclaim (research)'),
}
KEYS = {'NIFTY': 'NSE_INDEX|Nifty 50', 'SENSEX': 'BSE_INDEX|SENSEX'}
HOLD = 25


def _integer_timestamp(value):
    return isinstance(value, int) and not isinstance(value, bool)


def evaluate_price_strategy(symbol, strategy_id, bars, from_time=0):
    """Use finalized data supplied by the caller, with each signal known at source close.

    Source timestamps label bar opens. The chart ledger filters candle versions
    at observation time and saves the actual first-seen clock separately. A
    warehouse replay must apply its own availability and fill timestamps.
    """
    result = {'status': 'unavailable', 'reason': 'Strategy supports only its declared index.',
              'signals': [], '_evaluated': set()}
    if strategy_id not in STRATEGIES or STRATEGIES[strategy_id][0] != symbol:
        return result
    result.update(status='waiting', reason='Waiting for closed 1-minute candles.')
    day, last = None, -1
    prefix, arm = [], None
    for bar in bars:
        ts = bar.get('ts')
        stamp = bar.get('time', ts // 1000 if _integer_timestamp(ts) else None)
        if (not _integer_timestamp(stamp) or stamp <= last or stamp % 60 or stamp <= 0
                or ('ts' in bar and (not _integer_timestamp(ts) or ts != stamp * 1000))
                or bar.get('instrument', symbol) != symbol
                or bar.get('instrument_key', KEYS[symbol]) != KEYS[symbol]):
            return {**result, 'status': 'unavailable', 'reason': 'Invalid index identity or candle chronology.',
                    'signals': [], '_evaluated': set()}
        last = stamp
        local = datetime.fromtimestamp(stamp, IST)
        if local.date() != day:
            day = local.date()
            spec = session_spec(day.isoformat(), 'spot')
            midnight = int(local.replace(hour=0, minute=0, second=0).timestamp())
            start = midnight + spec.open_min * 60
            end = midnight + (spec.cas_start_min if spec.has_cas else spec.close_min) * 60
            prefix, arm = [], None
        if not spec.expected_candles or not start <= stamp < end:
            continue
        values = tuple(bar.get(k) for k in ('open', 'high', 'low', 'close'))
        if (stamp != start + len(prefix) * 60
                or not all(type(v) in (int, float) and isfinite(v) and v > 0 for v in values)
                or not values[2] <= min(values[0], values[3]) <= max(values[0], values[3]) <= values[1]):
            if stamp >= from_time:
                result.update(status='waiting', reason='Waiting for a valid contiguous spot prefix from the session open.')
            continue
        prior = prefix[-15:]
        prefix.append(values)
        if len(prior) < 15:
            if stamp >= from_time:
                result.update(status='waiting', reason='Waiting for prior 1-minute candles to establish volatility.')
            continue
        if stamp + (HOLD + 1) * 60 > end:
            if stamp >= from_time:
                result.update(status='ready', reason=None)
            continue
        if stamp >= from_time:
            result.update(status='ready', reason=None)
            result['_evaluated'].add(stamp)
        atr = sum(max(high - low, abs(high - previous[3]), abs(low - previous[3]))
                  for previous, (_, high, low, _) in zip(prior, prior[1:])) / 14
        opened, high, low, close = values
        if atr <= 0 or high <= low:
            continue
        resistance = max(row[1] for row in prior[-12:])
        support = min(row[2] for row in prior[-12:])
        body = close - opened
        sign, stop = 0, None
        if symbol == 'NIFTY':
            if arm:
                direction, level, breakout, tolerance = arm
                if stamp > breakout + 240 or direction * (close - level) <= 0:
                    arm = None
                # Any intersection with the retest band qualifies, including a wick beyond it.
                elif low <= level + tolerance and high >= level - tolerance and direction * body > 0:
                    sign = direction
                    stop = (min(low, level) - .15 * atr if sign > 0 else max(high, level) + .15 * atr)
                    arm = None
            if not arm and not sign:
                # Exclude the source bar even when it is the fifth minute.
                completed = (len(prefix) - 1) // 5 * 5
                older, newer = prefix[completed - 6][3], prefix[completed - 1][3]
                if newer > older and body >= .8 * atr and close >= resistance + .10 * atr:
                    arm = (1, resistance, stamp, .20 * atr)
                elif newer < older and -body >= .8 * atr and close <= support - .10 * atr:
                    arm = (-1, support, stamp, .20 * atr)
        elif body >= .8 * atr and low <= support - .10 * atr and close > support:
            sign, stop = 1, low - .15 * atr
        elif -body >= .8 * atr and high >= resistance + .10 * atr and close < resistance:
            sign, stop = -1, high + .15 * atr
        if not sign or stamp < from_time:
            continue
        risk = sign * (close - stop)
        if not .25 * atr <= risk <= 2.5 * atr:
            continue
        direction = 'CE' if sign > 0 else 'PE'
        label = STRATEGIES[strategy_id][1]
        result['signals'].append({'id': f'{strategy_id}-{stamp}', 'time': stamp, 'price': close,
                                  'direction': direction, 'text': label, 'reasons': [label],
                                  'entry': close, 'stop': stop, 'target': close + sign * 2 * risk,
                                  'time_stop_minutes': HOLD})
    return result
