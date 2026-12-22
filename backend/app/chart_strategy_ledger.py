"""Index-level chart research: durable signals and closed-minute outcomes."""
import asyncio
from collections import OrderedDict
from datetime import datetime, timedelta
import logging
import time

from pymongo import UpdateOne

from app.bar_events import subscribe_bar_closes
from app.candle_versions import asof_candle
from app.chart_analysis import analysis_catalog, research_strategies
from app.chart_data import IST
from app.session_spec import session_spec
from app.warehouse import load_option_flow_frame


SYMBOLS = {'NSE_INDEX|Nifty 50': 'NIFTY', 'BSE_INDEX|SENSEX': 'SENSEX', 'NSE_INDEX|Nifty Bank': 'BANKNIFTY'}
ATM = 'atm_premium_flow_scalp'
log = logging.getLogger(__name__)


def day_of(stamp):
    return datetime.fromtimestamp(stamp, IST).date().isoformat()


def session_times(day):
    spec = session_spec(day)
    midnight = int(datetime.fromisoformat(day).replace(tzinfo=IST).timestamp())
    end_min = spec.cas_start_min if spec.has_cas else spec.close_min
    return midnight + 60 * spec.open_min, midnight + 60 * end_min, bool(spec.expected_candles)


def signal_doc(key, sid, marker, now, session, end):
    source = marker['time']
    decision = source + 60
    hold = marker['time_stop_minutes']
    return {'_id': f'{key}:{sid}:{source}:{marker["direction"]}', 'instrument_key': key,
            'strategy_id': sid, 'strategy_name': marker['text'], 'direction': marker['direction'],
            'source_time': source, 'decision_time': decision, 'entry': marker['entry'],
            'stop': marker['stop'], 'target': marker['target'], 'session': session, 'reasons': marker['reasons'],
            'deadline': min(end, decision + int(hold) * 60) if hold else end, 'session_end': end,
            'origin': 'observed' if decision <= now < decision + 60 else 'replay',
            'first_seen_ms': int(now * 1000)}


def resolve_outcome(row, bars, now):
    """The signal was known at the CLOSE. Examine only following minutes.

    The open precedes the high/low. An open outside a boundary resolves a
    gap at that observed index price. Within-bar ordering otherwise is unknown.
    """
    direction = 1 if row['direction'] == 'CE' else -1
    def outcome(status, at=None, price=None):
        pts = None if price is None else round(direction * (price - row['entry']), 6)
        return {'status': status, 'exit_time': at, 'exit_price': price, 'result_points': pts}

    for t in range(row['decision_time'], row['deadline'], 60):
        if t + 60 > now:
            return outcome('active')
        bar = bars.get(t)
        if bar is None:
            # Give a late current close time to commit. Older holes invalidate
            # traversal; a subsequent repair can resolve them from the full day.
            if now < t + 120 and now < row['deadline']:
                return outcome('active')
            return outcome('data_gap', t + 60)
        opened = bar['open']
        if direction * (opened - row['stop']) <= 0:
            return outcome('stop', t, opened)
        if direction * (opened - row['target']) >= 0:
            return outcome('target', t, opened)
        stop = bar['low'] <= row['stop'] if direction > 0 else bar['high'] >= row['stop']
        target = bar['high'] >= row['target'] if direction > 0 else bar['low'] <= row['target']
        if stop and target:
            return outcome('ambiguous', t + 60)
        if stop or target:
            side = 'stop' if stop else 'target'
            return outcome(side, t + 60, row[side])
    if now < row['deadline']:
        return outcome('active')
    final = bars.get(row['deadline'] - 60)
    status = 'session_exit' if row['deadline'] == row['session_end'] else 'time_exit'
    return outcome(status, row['deadline'], final['close']) if final else outcome('data_gap', row['deadline'])


def _replay_strategy_state(instrument, ids, bars, day, start, end, cutoff, flow):
    strategies = research_strategies(bars, instrument, ids, start, flow)
    by_time = {bar['time']: bar for bar in bars if start <= bar['time'] < end}
    key = instrument['instrument_key']
    records, summary = [], {}
    for strategy in strategies:
        strategy.pop('_evaluated', None)
        for signal in strategy['signals']:
            # Recomputed signals belong to the playback clock, never the live journal.
            receipt = signal_doc(key, strategy['id'], signal, signal['time'] + 60, day, end)
            receipt['id'] = receipt.pop('_id')
            receipt['origin'] = 'replay'
            receipt.update(resolve_outcome(receipt, by_time, cutoff))
            records.append(receipt)
            category = (strategy['id'], receipt['status'])
            bucket = summary.setdefault(category, dict(strategy_id=strategy['id'], status=receipt['status'],
                                                       origin='replay', count=0, net_points=0))
            bucket['count'] += 1
            bucket['net_points'] += receipt['result_points'] or 0
    records.sort(key=lambda row: (row['decision_time'], row['id']), reverse=True)
    ledger = {'instrument_key': key, 'as_of_ms': cutoff * 1000, 'records': records, 'session_records': records,
              'active': [row for row in records if row['status'] == 'active'], 'summary': list(summary.values())}
    return strategies, ledger


class StrategyLedger:
    def __init__(self, db, clock=time.time):
        self.db, self.clock = db, clock
        self.rows = db.chart_strategy_signals
        self.locks = {key: asyncio.Lock() for key in SYMBOLS}
        self.cache = OrderedDict()
        self.indexed = False

    async def indexes(self):
        if not self.indexed:
            await self.rows.create_index([('instrument_key', 1), ('session', 1), ('strategy_id', 1)])
            await self.rows.create_index([('instrument_key', 1), ('source_time', -1), ('_id', -1)])
            self.indexed = True

    async def _bars(self, symbol, start, end, now):
        projection = {'_id': 0, 'bar_history': 0}
        prior = await self.db.candles_1m.find({'instrument': symbol, 'ts': {'$lt': start * 1000}},
                                              projection).sort('ts', -1).limit(400).to_list(400)
        session = await self.db.candles_1m.find({'instrument': symbol, 'ts': {
            '$gte': start * 1000, '$lt': min(int(now // 60 * 60), end) * 1000}}, projection).sort('ts', 1).to_list(1000)
        bars = []
        for doc in [*reversed(prior), *session]:
            row = asof_candle(doc, int(now * 1000), allow_legacy=True)
            if row and all(row.get(k) is not None for k in ('open', 'high', 'low', 'close')):
                bars.append({**{k: row.get(k) for k in ('open', 'high', 'low', 'close', 'volume')},
                             'time': int(doc['ts']) // 1000})
        return bars

    async def replay(self, instrument, timeframe, ids, cutoff, history):
        """Reconstruct decisions and exits with canonical 1m inputs through the cursor."""
        day = day_of(cutoff - 1)
        start, end, trading = session_times(day)
        symbol = SYMBOLS.get(instrument['instrument_key'])
        available = {row['id'] for row in analysis_catalog(instrument, timeframe)['strategies'] if row['available']}
        bars, flow = [], None
        if symbol and trading and available.intersection(ids):
            # Use the current stored candle revisions. The simulated clock still
            # limits the minute opens and applies to both decisions and exits.
            through = min(end, cutoff)
            stored = await self._bars(symbol, start, through, self.clock())
            saved = {bar['time']: bar for bar in stored}
            if any(stamp not in saved for stamp in range(start, through, 60)):
                # A session can be chartable via Upstox before its minutes reach the warehouse.
                # Keep warehouse precedence and use the same chart history fallback.
                from app.chart_research import closed_bars, subject_key
                minute_history = await history.history(instrument['instrument_key'], '1m', before=end, limit=1000)
                if subject_key(minute_history['instrument'], '1m') != subject_key(instrument, '1m'):
                    raise ValueError('Replay minute history belongs to a different instrument.')
                available_minutes = closed_bars(minute_history, '1m', self.clock(), limit=1000)
                merged = {bar['time']: bar for bar in available_minutes if bar['time'] < through}
                merged.update(saved)
                stored = [merged[stamp] for stamp in sorted(merged)]
                stored = [bar for bar in stored if bar['time'] < start][-400:] + [
                    bar for bar in stored if start <= bar['time'] < through]
            bars = [bar for bar in stored if bar['time'] + 60 <= cutoff]
            if ATM in ids and ATM in available:
                try:
                    flow = await load_option_flow_frame(self.db, symbol,
                                                        [bar['time'] * 1000 for bar in bars if bar['time'] >= start])
                except Exception:
                    log.exception('Replay ATM option flow unavailable for %s %s', symbol, day)
        return await asyncio.to_thread(_replay_strategy_state, instrument, ids, bars, day, start, end, cutoff, flow)

    async def day(self, key, day):
        """Reconcile one complete session, bounded warm-up, one indicator pass."""
        await self.indexes()
        start, end, trading = session_times(day)
        instrument = {'instrument_key': key, 'kind': 'index'}
        ids = [s['id'] for s in analysis_catalog(instrument, '1m')['strategies'] if s['available']]
        async with self.locks[key]:
            now = self.clock()
            cache_key = (key, day)
            cached = self.cache.get(cache_key)
            if cached and now < cached[0]:
                self.cache.move_to_end(cache_key)
                return cached[1]
            bars = await self._bars(SYMBOLS[key], start, end, now) if trading else []
            inputs_as_of_ms = int(now * 1000)
            session_bars = {b['time']: b for b in bars if start <= b['time'] < end}
            flow = None
            if ATM in ids and session_bars:
                try:
                    flow = await load_option_flow_frame(self.db, SYMBOLS[key], [t * 1000 for t in session_bars])
                except Exception:
                    log.exception('Chart option flow unavailable for %s %s', key, day)
            strategies = await asyncio.to_thread(research_strategies, bars if session_bars else [], instrument, ids, start, flow)
            now = self.clock()  # first observation follows evaluation, not its start
            existing = {r['_id']: r async for r in self.rows.find({'instrument_key': key, 'session': day})}
            generated = {}
            evaluated = {}
            for strategy in strategies:
                evaluated[strategy['id']] = strategy.pop('_evaluated', set())
                for marker in strategy['signals']:
                    doc = signal_doc(key, strategy['id'], marker, now, day, end)
                    generated[doc['_id']] = doc
            ops = []
            for identity in existing.keys() | generated.keys():
                old = existing.get(identity)
                if old and old.get('inputs_as_of_ms', 0) > inputs_as_of_ms:
                    continue
                doc = generated.get(identity)
                # An observed call keeps its actual decision even if inputs are
                # subsequently revised. Replayed levels can follow corrections.
                if old and (old['origin'] == 'observed' or doc is None):
                    doc = old
                if identity not in generated and doc['origin'] == 'replay':
                    if doc['source_time'] not in evaluated[doc['strategy_id']]:
                        # A lost prefix or option leg cannot disprove the setup. Keep
                        # the receipt and any confirmed exit; unclosed rows can still
                        # settle from subsequent candles or record a coverage gap.
                        if doc['status'] not in ('active', 'data_gap'):
                            continue
                        status = resolve_outcome(doc, session_bars, now)
                    else:
                        status = {'status': 'retracted', 'result_points': None, 'exit_time': None, 'exit_price': None}
                elif old and old['origin'] == 'observed' and old['status'] not in ('active', 'data_gap'):
                    # Observed outcomes freeze on their first conclusive settlement.
                    # A later data revision must not rewrite a live research receipt.
                    continue
                else:
                    status = resolve_outcome(doc, session_bars, now)
                persisted = {k: v for k, v in doc.items() if k not in (
                    '_id', 'origin', 'first_seen_ms', 'revision', 'inputs_as_of_ms')}
                persisted.update(status)
                if status['status'] == 'active':
                    persisted['checked_through'] = min(int(now // 60 * 60),
                                                       max(session_bars, default=doc['source_time']) + 60)
                if old and all(old.get(k) == v for k, v in persisted.items()):
                    continue
                persisted['inputs_as_of_ms'] = inputs_as_of_ms
                if old:
                    # Concurrent workers cannot replace a newer receipt or revive
                    # an already-settled observed plan. A lost CAS is read again.
                    ops.append(UpdateOne({'_id': identity, 'revision': old.get('revision')},
                                         {'$set': persisted, '$inc': {'revision': 1}}))
                else:
                    ops.append(UpdateOne({'_id': identity}, {'$setOnInsert': {**persisted, 'revision': 1,
                        'origin': doc['origin'], 'first_seen_ms': doc['first_seen_ms']}}, upsert=True))
            if ops:
                await self.rows.bulk_write(ops, ordered=False)
            # Fresh minute wakes must see the new candle; option data can arrive
            # after spot. Bound retries within each minute and older page reads.
            expires = min(now + 25, (int(now) // 60 + 1) * 60 + 1) if start <= now < end + 120 else now + 300
            result = (strategies, list(session_bars))
            self.cache[cache_key] = (expires, result)
            while len(self.cache) > 14:
                self.cache.popitem(last=False)
            return result

    async def preview(self, key, timeframe, ids, before):
        instrument = {'instrument_key': key, 'kind': 'index' if key in SYMBOLS else ''}
        catalog = {s['id']: s for s in analysis_catalog(instrument, timeframe)['strategies']}
        output = {sid: {'id': sid, 'status': 'unavailable', 'reason': (catalog.get(sid) or {}).get('reason')
                        or 'Unsupported chart research strategy.', 'signals': [], 'signal_mode': 'snapshot',
                        'replay_from': None, 'closed_through': None} for sid in ids}
        if not any((catalog.get(sid) or {}).get('available') for sid in ids):
            return list(output.values())
        upper = min(int(self.clock()) // 60 * 60, before or int(self.clock()))
        stamps = await self.db.candles_1m.find({'instrument': SYMBOLS[key], 'ts': {'$lt': upper * 1000}},
                                               {'_id': 0, 'ts': 1}).sort('ts', -1).limit(600).to_list(600)
        days = list(dict.fromkeys(day_of(r['ts'] / 1000) for r in stamps))[:3]
        first = stamps[-1]['ts'] // 1000 if stamps else None
        times = []
        for sid in ids:
            if (catalog.get(sid) or {}).get('available'):
                output[sid].update(status='waiting', reason='Waiting for closed 1-minute candles.')
        for date in reversed(days):
            strategies, observed = await self.day(key, date)
            times.extend(stamp for stamp in observed if first <= stamp < upper)
            for strategy in strategies:
                if (row := output.get(strategy['id'])) is not None:
                    row.update(status=strategy['status'], reason=strategy['reason'])
                    row['signals'].extend(m for m in strategy['signals'] if first <= m['time'] < upper)
        for row in output.values():
            row.update(replay_from=min(times, default=None), closed_through=max(times, default=None))
        return list(output.values())

    async def results(self, key, ids, limit, before=None):
        if key not in SYMBOLS:
            raise ValueError('Chart strategy results require a supported index.')
        await self.indexes()
        query = {'instrument_key': key, 'strategy_id': {'$in': ids}}
        page = dict(query)
        if before:
            try:
                stamp, identity = before.split('|', 1)
                stamp = int(stamp)
                if stamp < 0 or len(identity) > 300:
                    raise ValueError
            except ValueError:
                raise ValueError('Invalid results cursor')
            page['$or'] = [{'source_time': {'$lt': stamp}}, {'source_time': stamp, '_id': {'$lt': identity}}]
        def public(r):
            return {**{k: v for k, v in r.items() if k not in ('_id', 'revision', 'inputs_as_of_ms')}, 'id': r['_id']}
        order = [('source_time', -1), ('_id', -1)]
        now = self.clock()
        today = day_of(now)
        history, active, summary = await asyncio.gather(
            self.rows.find(page).sort(order).limit(limit + 1).to_list(limit + 1),
            self.rows.find({**query, 'status': 'active', 'session': today, 'deadline': {'$gt': now},
                            'checked_through': {'$gte': now - 120}}).sort(order).to_list(None),
            self.rows.aggregate([{'$match': query}, {'$group': {'_id': {f: '$' + f for f in ('strategy_id', 'origin', 'status')},
                'count': {'$sum': 1}, 'net_points': {'$sum': '$result_points'}}}]).to_list(None))
        recent = (await self.rows.find({**query, 'session': today}).sort(order).limit(limit).to_list(limit)
                  if before else [row for row in history[:limit] if row['session'] == today])
        last = history[limit - 1] if len(history) > limit else None
        return {'instrument_key': key, 'as_of_ms': int(now * 1000), 'active': list(map(public, active)),
                'session_records': list(map(public, recent)),
                'records': list(map(public, history[:limit])), 'summary': [
                    {**r['_id'], 'count': r['count'], 'net_points': r['net_points']} for r in summary],
                'next_cursor': f"{last['source_time']}|{last['_id']}" if last else None}

    async def advance(self, key):
        """Replay skipped trading days before moving the durable cursor forward."""
        now = self.clock()
        today = day_of(now)
        cursor = await self.db.chart_strategy_cursors.find_one({'_id': key})
        day = (cursor or {}).get('session')
        if not day:
            latest = await self.db.candles_1m.find_one({'instrument': SYMBOLS[key], 'ts': {'$lte': now * 1000}},
                                                      {'ts': 1}, sort=[('ts', -1)])
            if not latest:
                return
            day = day_of(latest['ts'] / 1000)
        # A long shutdown must not consume the current observation window while
        # replaying old sessions. Serve today first, then one missed date per wake.
        if day < today:
            current_open, current_end, current_trading = session_times(today)
            if current_trading and current_open <= now <= current_end + 120:
                await self.day(key, today)
        start, end, trading = session_times(day)
        if trading and now >= start:
            await self.day(key, day)
        if day < today or (day == today and (not trading or now >= end + 120)):
            tomorrow = (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat()
            await self.db.chart_strategy_cursors.update_one({'_id': key}, {'$max': {'session': tomorrow}}, upsert=True)
        elif not cursor:
            await self.db.chart_strategy_cursors.update_one({'_id': key}, {'$max': {'session': day}}, upsert=True)

    async def run(self):
        with subscribe_bar_closes() as closed:
            while True:
                closed.clear()
                for key in SYMBOLS:
                    try:
                        await self.advance(key)
                    except Exception:
                        log.exception('Chart strategy journal could not advance %s', key)
                try:
                    await asyncio.wait_for(closed.wait(), timeout=30)
                except asyncio.TimeoutError:
                    pass
