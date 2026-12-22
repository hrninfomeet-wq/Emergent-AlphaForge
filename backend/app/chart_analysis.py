"""Read-only analysis of already closed chart candles. No data or execution I/O."""
from __future__ import annotations

import math

import pandas as pd

from app import chart_atr_sigma, chart_sensex_fibonacci, chart_optimized
from app.context_signals import recent_sr_levels, reversal_candle
from app.features.registry import materialize_features
from app.indicators import atr, detect_fvg, detect_swing_points, precompute_all_indicators, cas_window_mask
from app.chart_data import TIMEFRAME_SECONDS
from app.chart_price_strategies import STRATEGIES as PRICE_STRATEGIES, evaluate_price_strategy
from app.chart_structure import live_structure
from app.session_spec import session_spec
from app.strategies.base import build_eval_ctx, build_live_eval_ctx, validate_signal
from app.strategies.plugins.atm_premium_flow_scalp import AtmPremiumFlowScalp
from app.strategies.plugins.fibonacci_pullback import FibonacciPullback
from app.strategies.plugins.sensex_vwap_mean_reversion import SensexVWAPMeanReversion
from app.strategies.plugins.smc_liquidity_sweep_fvg import SMCLiquiditySweepFVG

_OVERLAYS = {
    'support_resistance': 'Support / resistance', 'fvg': 'Fair value gaps',
    'order_blocks': 'Order blocks', 'structure_breaks': 'Structure breaks',
    'change_of_character': 'Change of character',
    'displacement': 'Displacement', 'patterns': 'Rejection candles',
    'premium_discount': 'Premium / discount', 'volume_imbalance': 'Volume imbalance',
}
# Only these reviewed plugins run inside the read-only chart service.
_OPTIMIZED = {p.id: p for p in (chart_atr_sigma.PRESET, chart_sensex_fibonacci.PRESET)}
REPLAY_IDS = {AtmPremiumFlowScalp.id, SensexVWAPMeanReversion.id, *_OPTIMIZED}
_STRATEGIES = {s.id: s for s in (
    FibonacciPullback(), SMCLiquiditySweepFVG(), AtmPremiumFlowScalp(), SensexVWAPMeanReversion()
)}
_UNAVAILABLE = {
    'premium_momentum': ('Premium momentum', 'Requires the premium session engine and option data.'),
}
_KEYS = {'NSE_INDEX|Nifty 50': 'NIFTY', 'NSE_INDEX|Nifty Bank': 'BANKNIFTY', 'BSE_INDEX|SENSEX': 'SENSEX'}


def _scope(instrument, timeframe, strategy):
    key = instrument.get('instrument_key') if isinstance(instrument, dict) else None
    symbol = _KEYS.get(key)
    if symbol is None or instrument.get('kind') != 'index':
        return 'Strategy supports only its declared index instruments.'
    if symbol not in strategy.supported_instruments:
        return 'Supported spot indices: ' + ', '.join(strategy.supported_instruments) + '.'
    if timeframe not in strategy.supported_timeframes or timeframe != '1m':
        return 'Preview currently supports reviewed 1-minute strategy inputs only.'
    return None


def analysis_catalog(instrument, timeframe):
    overlays = [dict(id=k, label=v, available=(k != 'volume_imbalance' and timeframe in TIMEFRAME_SECONDS),
                     reason=('Requires order-flow data.' if k == 'volume_imbalance' else None))
                for k, v in _OVERLAYS.items()]
    strategies = []
    for s in _STRATEGIES.values():
        # Both supported views share the same canonical one-minute decision.
        reason = _scope(instrument, '1m' if timeframe == '5m' else timeframe, s)
        strategies.append(dict(id=s.id, name=s.name, available=reason is None, reason=reason))
    for sid, (symbol, label) in PRICE_STRATEGIES.items():
        reason = _price_scope(instrument, timeframe, symbol)
        strategies.append(dict(id=sid, name=label, available=reason is None, reason=reason,
                               research_note='One-lot option replay lost after costs, 1 Nov–2 Dec 2026.'))
    for preset in _OPTIMIZED.values():
        reason = _price_scope(instrument, timeframe, preset.symbol)
        strategies.append(dict(id=preset.id, name=preset.name, available=reason is None,
                               reason=reason, preset=dict(preset.profile), research_note=preset.note))
    strategies.extend(dict(id=k, name=name, available=False, reason=reason)
                      for k, (name, reason) in _UNAVAILABLE.items())
    return {'overlays': overlays, 'strategies': strategies}


def _price_scope(instrument, timeframe, symbol):
    if not isinstance(instrument, dict) or instrument.get('kind') != 'index' or _KEYS.get(instrument.get('instrument_key')) != symbol:
        return f'Supported spot index: {symbol}.'
    if timeframe not in ('1m', '5m'):
        return 'Requires closed 1-minute spot inputs.'
    return None


def _frame(bars):
    if not isinstance(bars, list) or len(bars) > 2000:
        raise ValueError('Invalid candle list')
    result = []
    last = -1
    for b in bars:
        if not isinstance(b, dict): raise ValueError('Invalid candle')
        t = b.get('time')
        if isinstance(t, bool) or not isinstance(t, int) or t <= last or t <= 0:
            raise ValueError('Candle times must be strictly increasing integer seconds')
        values = []
        for name in ('open', 'high', 'low', 'close'):
            v = b.get(name)
            if isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) or v <= 0:
                raise ValueError('Invalid OHLC')
            values.append(float(v))
        o, h, l, c = values
        if l > min(o, c) or h < max(o, c) or l > h: raise ValueError('Invalid OHLC bounds')
        volume = b.get('volume')
        if volume is not None and (isinstance(volume, bool) or not isinstance(volume, (int, float)) or not math.isfinite(volume) or volume < 0):
            raise ValueError('Invalid volume')
        result.append({'ts': t * 1000, 'open': o, 'high': h, 'low': l, 'close': c,
                       'volume': float(volume) if volume is not None else float('nan')})
        last = t
    return pd.DataFrame(result, columns=['ts', 'open', 'high', 'low', 'close', 'volume'])


def _empty():
    return {'lines': [], 'zones': [], 'markers': [], 'warnings': []}


def _marker(kind, t, price, direction, text, reasons=None):
    return {'id': f'{kind}-{t}', 'time': int(t), 'price': float(price), 'direction': direction,
            'text': text, 'reasons': reasons or []}


def _strategy_marker(plugin, row, signal):
    entry = float(row.close)
    sign = 1 if signal.direction == 'CE' else -1
    return {**_marker(plugin.id, int(row.ts // 1000), entry, signal.direction, plugin.name, signal.reasons),
            'entry': entry, 'stop': entry - sign * signal.spot_stop_pts,
            'target': entry + sign * signal.spot_target_pts, 'time_stop_minutes': signal.time_stop_minutes}


def _attach_preview_flow(frame, flow, columns):
    # Join exact decision timestamps; an earlier minute or the opposite option
    # leg cannot stand in for a missing print. Ambiguous minutes are unknown.
    if flow is None or 'ts' not in flow:
        return frame.assign(**dict.fromkeys(columns, float('nan')))
    unique = flow.drop_duplicates('ts', keep=False).set_index('ts')
    aligned = unique.reindex(index=frame['ts'], columns=columns).apply(pd.to_numeric, errors='coerce')
    return frame.assign(**{col: aligned[col].to_numpy(dtype=float, na_value=float('nan'))
                           for col in columns})


def _replay_strategy(frame, plugin, symbol, flow, from_time=0, evaluated=None):
    params = plugin.default_params()
    uses_flow = plugin.id == AtmPremiumFlowScalp.id
    if uses_flow:
        frame = _attach_preview_flow(frame, flow, plugin.required_data)
    # Both reviewed session_precompute implementations are causal at each row:
    # trailing ATR ranks for VWAP, and chronological admissions for ATM Flow.
    # Reusing that work avoids rerunning the session budget for each prefix.
    extras = plugin.session_precompute(frame, params)
    signals = []
    reason = None
    status = 'ready'
    session_strategy = plugin.id in REPLAY_IDS
    # Same rolling warm-up/gap contract used by the legacy Fibonacci/SMC preview.
    warm = frame.gap_before.rolling(60, min_periods=60).sum().eq(0) if not session_strategy else None
    for day, group in frame.groupby('session_date', sort=False):
        spec = session_spec(day, 'spot')
        open_ts = int(group.iloc[0]['dt'].normalize().timestamp() * 1000) + spec.open_min * 60_000
        continuous = True
        for minute, (i, row) in enumerate(group.iterrows()):
            reason = None
            status = 'ready'
            # VWAP and ATM admission budgets both require the session prefix.
            continuous = continuous and row.ts == open_ts + minute * 60_000
            if row.ts < from_time * 1000:
                continue
            if not spec.expected_candles or (session_strategy and not continuous):
                status, reason = 'waiting', 'Waiting for complete 1-minute spot candles from the session open.'
                continue
            if row.in_cas_window:
                status, reason = 'unavailable', 'Preview is unavailable during the closing auction.'
                continue
            if uses_flow and not all(math.isfinite(row[c]) for c in plugin.required_data):
                status, reason = 'waiting', 'Waiting for ATM option data: both call and put candles and usable volume and open-interest baselines are required.'
                continue
            if not session_strategy and not warm.iloc[i]:
                status, reason = 'waiting', 'Requires 60 closed candles without an intraday gap.'
                continue
            ready_inputs = ('adx', 'atr', 'vwap') if uses_flow else ('atr', 'rsi', 'vwap') if session_strategy else ()
            if i == 0 or not all(math.isfinite(row[c]) for c in ready_inputs):
                status, reason = 'waiting', 'Waiting for closed candles to warm up strategy indicators.'
                continue
            ctx = build_eval_ctx(history_df=frame.iloc[:i + 1], i=i, instrument=symbol,
                                 session_date=day, session_extras=extras)
            signal = validate_signal(plugin.evaluate(row, frame.iloc[i - 1], params, ctx))
            if evaluated is not None:
                evaluated.add(int(row.ts // 1000))
            if signal.direction != 'NONE' and not signal.blockers:
                signals.append(_strategy_marker(plugin, row, signal))
    return {'status': status, 'reason': reason, 'signals': signals}


def research_strategies(bars, instrument, ids, from_time, option_flow=None):
    """Evaluate all selected plugins against one enriched minute series."""
    valid = {s['id']: s for s in analysis_catalog(instrument, '1m')['strategies']}
    frame = _frame(bars)
    if not frame.empty:
        frame = precompute_all_indicators(frame)
    results = []
    for sid in ids:
        item = valid.get(sid)
        result = {'id': sid, 'signal_mode': 'snapshot', 'signals': [], 'status': 'unavailable',
                  'reason': (item or {}).get('reason') or 'Unsupported chart research strategy.'}
        if item and item['available']:
            if sid in _OPTIMIZED:
                result.update(chart_optimized.evaluate(_OPTIMIZED[sid], frame, from_time))
            elif sid in PRICE_STRATEGIES:
                result.update(evaluate_price_strategy(_KEYS[instrument['instrument_key']], sid, bars, from_time))
            elif frame.empty:
                result.update(status='waiting', reason='Waiting for closed 1-minute candles.')
            else:
                evaluated = set()
                result.update(_replay_strategy(frame, _STRATEGIES[sid], _KEYS[instrument['instrument_key']],
                                               option_flow, from_time, evaluated))
                result['_evaluated'] = evaluated
        results.append(result)
    return results


def analyze_closed_bars(bars, instrument, timeframe, strategy_id=None, *, option_flow=None):
    frame = _frame(bars)
    overlays = {k: _empty() for k in _OVERLAYS}
    overlays['volume_imbalance']['warnings'].append('Unavailable: order-flow data is not supplied by chart candles.')
    strategy = {'id': strategy_id, 'status': 'not_selected', 'reason': None, 'signals': []}
    if strategy_id in REPLAY_IDS or strategy_id in PRICE_STRATEGIES:
        strategy['signal_mode'] = 'snapshot'
    warnings = []
    if strategy_id:
        strategy.update(status='unavailable', reason='Strategy is not in the reviewed chart preview allowlist.')
        if strategy_id in _UNAVAILABLE: strategy['reason'] = _UNAVAILABLE[strategy_id][1]
        elif strategy_id in _OPTIMIZED:
            strategy['reason'] = _price_scope(instrument, timeframe, _OPTIMIZED[strategy_id].symbol)
            if strategy['reason'] is None and timeframe != '1m':
                strategy['reason'] = 'Requires closed 1-minute spot inputs.'
        elif strategy_id in _STRATEGIES: strategy['reason'] = _scope(instrument, timeframe, _STRATEGIES[strategy_id])
        elif strategy_id in PRICE_STRATEGIES:
            strategy['reason'] = _price_scope(instrument, timeframe, PRICE_STRATEGIES[strategy_id][0])
            if strategy['reason'] is None and timeframe != '1m':
                strategy['reason'] = 'Requires closed 1-minute spot inputs.'
    if frame.empty:
        warnings.append('No closed candles available.')
        if strategy_id and strategy['reason'] is None:
            strategy['reason'] = 'Insufficient closed candles.'
            if strategy_id in REPLAY_IDS or strategy_id in PRICE_STRATEGIES:
                strategy['status'] = 'waiting'
        return {'overlays': overlays, 'strategy': strategy, 'warnings': warnings}
    segment = 'options' if instrument.get('kind') in ('option', 'future') else 'spot'
    if timeframe == '1m':
        enriched = precompute_all_indicators(frame, segment=segment)
    else:
        # The strategy enrichment pipeline assumes one-minute gap spacing.
        # Overlays need only these three causal inputs on the selected bars.
        step = TIMEFRAME_SECONDS[timeframe]
        if step < 86400:
            dates = pd.to_datetime(frame.ts, unit='ms', utc=True).dt.tz_convert('Asia/Kolkata').dt.date
            holes = frame.index[(dates == dates.shift()) & (frame.ts.diff() > step * 1000)]
            if len(holes):
                frame = frame.loc[holes[-1]:].copy()
                warnings.append('Structure restarts after the latest intraday data gap.')
            if segment == 'spot':
                frame = frame.loc[~cas_window_mask(frame)].copy()
        if frame.empty:
            warnings.append('No closed continuous-session candles available.')
            return {'overlays': overlays, 'strategy': strategy, 'warnings': warnings}
        enriched = detect_swing_points(frame)
        enriched['atr'] = atr(frame)
        enriched['fvg'] = detect_fvg(frame)
    enriched = materialize_features(enriched, {}, ['swing_levels', 'displacement', 'choch', 'fvg_zones', 'order_block', 'premium_discount'], {})
    last = enriched.iloc[-1]
    levels = recent_sr_levels(enriched, len(enriched)-1)
    for kind, color in [('support', '#22a67a'), ('resistance', '#dd6b60')]:
        for n, price in enumerate(levels[kind][-10:]):
            overlays['support_resistance']['lines'].append({'id': f'{kind}-{n}', 'price': price, 'label': kind, 'color': color})
    # Only the current carried zone is emitted; its first appearance is the
    # known confirmation time, never the earlier candle that supplied its bound.
    for oid, prefix, active, label, color in [('fvg','fvg','fvg_state','FVG','#4c8dcb'), ('order_blocks','ob','ob_active','Order block','#b082dc')]:
        is_active = last[active] == 'active' if oid == 'fvg' else bool(last[active])
        top, bottom = last[f'{prefix}_top'], last[f'{prefix}_bottom']
        if is_active and pd.notna(top) and pd.notna(bottom):
            sig = (top, bottom, last[f'{prefix}_dir'])
            start = len(enriched)-1
            while start > 0:
                prev = enriched.iloc[start-1]
                if (prev[f'{prefix}_top'], prev[f'{prefix}_bottom'], prev[f'{prefix}_dir']) != sig: break
                start -= 1
            overlays[oid]['zones'].append({'id': f'{oid}-{int(enriched.iloc[start].ts / 1000)}',
                'start': int(enriched.iloc[start].ts / 1000), 'end': int(last.ts / 1000),
                'low': float(bottom), 'high': float(top), 'label': label, 'color': color})
    for _, row in enriched.tail(100).iterrows():
        t = int(row.ts / 1000)
        pattern = reversal_candle(row)
        if pattern:
            overlays['patterns']['markers'].append(_marker('pattern', t, row.close, pattern, 'Rejection candle'))
        if row['displacement']:
            overlays['displacement']['markers'].append(_marker('displacement', t, row.close, 'BULLISH' if row.close > row.open else 'BEARISH', 'Displacement'))
        for col, direction in [('bos_up','BULLISH'), ('bos_down','BEARISH'), ('choch_up','BULLISH'), ('choch_down','BEARISH')]:
            concept, label = ('structure_breaks', 'Break of structure') if col.startswith('bos') else ('change_of_character', 'Change of character')
            if row[col]: overlays[concept]['markers'].append(_marker(col, t, row.close, direction, label))
    overlays['structure_breaks']['markers'] = overlays['structure_breaks']['markers'][-100:]
    hi, lo = last['last_swing_high_level'], last['last_swing_low_level']
    if pd.notna(hi) and pd.notna(lo) and hi > lo:
        # The pair is available only after both prior swing levels have been
        # shifted into the current bar. Scan back only while that pair was
        # already known; do not draw a range over earlier unknown candles.
        start = len(enriched) - 1
        while start > 0:
            prev = enriched.iloc[start - 1]
            if prev['last_swing_high_level'] != hi or prev['last_swing_low_level'] != lo:
                break
            start -= 1
        start_time = int(enriched.iloc[start].ts / 1000)
        end_time = int(last.ts / 1000)
        mid = (float(hi) + float(lo)) / 2.0
        overlays['premium_discount']['lines'].append(
            {'id': 'equilibrium', 'price': mid, 'label': 'Current equilibrium', 'color': '#9c9fc1'})
        for name, low, high, color in [('discount', float(lo), mid, '#22a67a'),
                                       ('premium', mid, float(hi), '#dd6b60')]:
            overlays['premium_discount']['zones'].append(
                {'id': f'{name}-{start_time}', 'start': start_time, 'end': end_time,
                 'low': low, 'high': high, 'label': name.title(), 'color': color})
        overlays['premium_discount']['warnings'].append(f"Current swing range: {last['range_state']} ({last['premium_discount_pct']:.1f}).")
    else:
        overlays['premium_discount']['warnings'].append('Swing range unavailable.')
    if strategy_id in _OPTIMIZED and strategy['reason'] is None:
        result = chart_optimized.evaluate(_OPTIMIZED[strategy_id], enriched)
        result.pop('_evaluated')
        strategy.update(result)
    elif strategy_id in PRICE_STRATEGIES and strategy['reason'] is None:
        result = evaluate_price_strategy(_KEYS[instrument['instrument_key']], strategy_id, bars)
        result.pop('_evaluated')
        strategy.update(result)
    elif strategy_id in REPLAY_IDS and strategy['reason'] is None:
        strategy.update(_replay_strategy(enriched, _STRATEGIES[strategy_id],
                                         _KEYS[instrument['instrument_key']], option_flow))
    elif strategy_id in _STRATEGIES and strategy['reason'] is None:
        # Reject recent intra-session holes and auction bars instead of claiming
        # preview parity with a partial or frozen price series.
        tail = enriched.tail(60)
        if len(tail) < 60 or bool(tail['gap_before'].any()):
            strategy['reason'] = 'Requires 60 closed candles without an intraday gap.'
        elif bool(cas_window_mask(enriched).iloc[-1]):
            strategy['reason'] = 'Preview is unavailable during the closing auction.'
        else:
            s = _STRATEGIES[strategy_id]; params = s.default_params(); i = len(enriched)-1
            ctx = build_live_eval_ctx(s, enriched, i, _KEYS[instrument['instrument_key']], params)
            signal = validate_signal(s.evaluate(last, enriched.iloc[i-1], params, ctx))
            strategy.update(status='ready', reason=None)
            if signal.direction != 'NONE' and not signal.blockers:
                strategy['signals'].append(_strategy_marker(s, last, signal))
            elif signal.blockers:
                strategy['reason'] = '; '.join(signal.blockers)
    return {'overlays': overlays, 'strategy': strategy, 'warnings': warnings,
            'live_structure': live_structure(bars, instrument, timeframe)}
