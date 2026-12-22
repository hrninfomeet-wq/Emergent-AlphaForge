"""Live chart drawings from confirmed, contiguous intraday candles."""
from datetime import datetime

from app.chart_data import IST, TIMEFRAME_SECONDS, chart_session


def _line_at(line, stamp):
    slope = (line['to_price'] - line['from_price']) / (line['to_time'] - line['from_time'])
    # Retain sub-tick slopes but remove binary noise that turns exact touches into exits.
    return round(line['to_price'] + slope * (stamp - line['to_time']), 8)


def _converging_triangle(levels, session):
    if len(levels) != 2 or any(line['from_time'] is None for line in levels.values()):
        return None
    low, high = levels['support'], levels['resistance']
    if low['to_price'] <= low['from_price'] or high['to_price'] >= high['from_price']:
        return None
    turns = sorted((line[key], kind) for kind, line in levels.items() for key in ('from_time', 'to_time'))
    if any(t1 == t2 or a == b for (t1, a), (t2, b) in zip(turns, turns[1:])):
        return None
    known_since = max(high['confirmed_time'], low['confirmed_time'])
    for bar in reversed(session):
        upper, lower = _line_at(high, bar['time']), _line_at(low, bar['time'])
        if not lower < bar['close'] < upper:
            return None
        if bar['time'] == known_since:
            break
    stamp = session[-1]['time']
    return {'kind': 'converging_triangle', 'time': stamp,
            'upper': _line_at(high, stamp), 'lower': _line_at(low, stamp)}


def _triangle_break(levels, session):
    """Only the preceding close's confirmed guides can define a break on this bar."""
    if not _converging_triangle(levels, session[:-1]):
        return None
    bar = session[-1]
    stamp, close = bar['time'], bar['close']
    upper = _line_at(levels['resistance'], stamp)
    lower = _line_at(levels['support'], stamp)
    if lower >= upper or lower <= close <= upper:
        return None  # No direction at the apex, on a touch or on a wick alone.
    above = close > upper
    return {'kind': 'triangle_up' if above else 'triangle_down', 'time': stamp,
            'price': upper if above else lower, 'close': close}


def live_structure(bars, instrument, timeframe):
    """Return the latest chart snapshot. A pivot needs two closed bars on either side."""
    if not bars or timeframe not in ('1m', '5m'):
        return None
    last_day = datetime.fromtimestamp(bars[-1]['time'], IST)
    spec = chart_session(last_day.date().isoformat(), instrument)
    step = TIMEFRAME_SECONDS[timeframe]
    midnight = int(last_day.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    start = midnight + spec.open_min * 60
    end = midnight + (spec.cas_start_min if spec.has_cas else spec.close_min) * 60
    session = [bar for bar in bars if start <= bar['time'] and bar['time'] + step <= end]
    if not spec.expected_candles or not session:
        return None
    # Restart after a missing candle. Earlier anchors would span unobserved prices.
    first = len(session) - 1
    while first and session[first]['time'] - session[first - 1]['time'] == step:
        first -= 1
    session = session[first:]
    levels, last_pivot = {}, {}
    event = triangle_break = None
    for i, bar in enumerate(session):
        # Preserve the old guides before this bar retires a level or confirms a new pivot.
        if i == len(session) - 1 and len(levels) == 2:
            triangle_break = _triangle_break(levels, session)
        breaks, reclaims = [], []
        for kind, line in list(levels.items()):
            level = line['price']
            if kind == 'support':
                broken, reclaimed = bar['close'] < level, bar['low'] < level < bar['close']
                break_name, sweep_name = 'bearish_break', 'low_reclaim'
            else:
                broken, reclaimed = bar['close'] > level, bar['high'] > level > bar['close']
                break_name, sweep_name = 'bullish_break', 'high_rejection'
            if broken:
                breaks.append((break_name, level))
                del levels[kind]
                last_pivot.pop(kind, None)
            elif reclaimed:
                reclaims.append((sweep_name, level))
        candidates = breaks or reclaims
        if candidates:
            # An outside bar can reclaim both sides. OHLC cannot order its two wicks.
            event = ({'kind': candidates[0][0], 'time': bar['time'], 'price': candidates[0][1]}
                     if len(candidates) == 1 else None)
        if i < 4:
            continue
        left, pivot, right = session[i - 4:i - 2], session[i - 2], session[i - 1:i + 1]
        for kind, field, extreme in [('support', 'low', min), ('resistance', 'high', max)]:
            price = pivot[field]
            # Keep the last touch when a high/low forms a plateau.
            if price != extreme(c[field] for c in [*left, pivot, *right]) or any(c[field] == price for c in right):
                continue
            previous = last_pivot.get(kind)
            levels[kind] = {
                'kind': kind, 'from_time': previous['time'] if previous else None,
                'from_price': previous[field] if previous else None,
                'to_time': pivot['time'], 'to_price': price, 'price': price,
                'confirmed_time': bar['time'],
            }
            last_pivot[kind] = pivot
    return {'as_of': session[-1]['time'], 'lines': list(levels.values()),
            'event': event, 'pattern': _converging_triangle(levels, session),
            'triangle_break': triangle_break}
