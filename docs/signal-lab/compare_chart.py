"""Compare archived NIFTY index presets using later prices. Local Mongo reads only."""
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import pandas as pd
from pymongo import MongoClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'backend'))
from app.backtest import run_backtest
from app.indicators import precompute_all_indicators
from app.instruments import UNDERLYING_META, contract_identity_key
from app.opening_study import opening_ms, MINUTE, valid_bar
from app.premium_chart import tick, cost
from app.regime import classify_regime_series
from app.strategies.plugins.atr_sigma_router import ATRSigmaRouter
from app.strategies.plugins.explosive_reversal import ExplosiveReversal
from app.strategies.plugins.fibonacci_pullback import FibonacciPullback
from app.strategies.plugins.vwap_mean_reversion import VWAPMeanReversion
from scripts.research.opening_study import terms, identity_ok

PLUGINS = {p.id: p for p in (ATRSigmaRouter(), ExplosiveReversal(), FibonacciPullback(), VWAPMeanReversion())}
IST = timezone(timedelta(hours=5, minutes=30))
FILTERS = dict(min_confidence_score=60, allowed_regimes=['TREND', 'TREND_EXPANDING', 'MIXED'])


def presets(db):
    distinct = {}
    for row in db.presets.find({'config.instrument': 'NIFTY'}).sort('saved_at', 1):
        cfg = row['config']
        ex = cfg.get('execution', {})
        sid = cfg['strategy_id']
        if (str(row['saved_at'])[:10] > '2026-08-30' or sid not in PLUGINS or
                ex.get('moneyness') != 'atm' or ex.get('dte_filter') or ex.get('exit_mode') != 'spot_exit'
                or (ex.get('trade_window_start'), ex.get('trade_window_end')) != ('09:25', '14:45')):
            continue
        params = PLUGINS[sid].merged_params(cfg['params'])
        distinct[(sid, json.dumps(params, sort_keys=True))] = (row['name'], sid, params)
    return list(distinct.values())


def day(ms):
    return datetime.fromtimestamp(ms / 1000, IST).date().isoformat()


def pnl(trade, expiry, resolve, db, symbol="NIFTY"):
    ts, end = trade['entry_ts'], trade['exit_ts']
    step = UNDERLYING_META[symbol]['strike_step']
    strike = step * int(trade['entry_price'] / step + .5)
    side = trade['direction']
    row = dict(day=day(ts), signal=trade['ist_time'], side=side, strike=strike, expiry=expiry,
               exit=datetime.fromtimestamp(end / 1000, IST).strftime('%H:%M'), net=None, stress=None, delayed=None)
    ref = resolve(expiry, strike, side)
    if not ref or end <= ts or day(end) != day(ts):
        return row
    query, key, lot = ref
    stamps = {ts, ts+MINUTE, ts+2*MINUTE, end+MINUTE, end+2*MINUTE}
    bars = defaultdict(list)
    for b in db.options_1m.find(dict(query, ts={'$in': sorted(stamps)}), {'_id': 0}):
        bars[b['ts']].append(b)
    def price(t):
        if len(bars[t]) != 1:
            return None
        b = bars[t][0]
        if (valid_bar(b, t) and (b.get('volume') or 0) >= lot and b.get('bar_end_ts', t+MINUTE) == t+MINUTE
                and identity_ok(b.get('instrument_key'), symbol, expiry)
                and contract_identity_key(b['instrument_key'], expiry) == key
                and b.get('contract_key') in (None, key)):
            return b['open']
    if not price(ts):
        return row
    for name, shift, spread in [('net', 1, .005), ('stress', 1, .01), ('delayed', 2, .005)]:
        entry, exit_price = price(ts+shift*MINUTE), price(end+shift*MINUTE)
        if not entry or not exit_price:
            continue
        buy, sell = tick(entry*(1+spread), True), tick(exit_price*(1-spread))
        row[name] = round((sell-buy)*lot-cost(symbol, buy, sell, lot, row['day']), 2)
    return row


def summary(group):
    totals = Counter()
    equity = peak = dd = 0
    for r in group:
        if r['net'] is None:
            continue
        paise = round(r['net']*100)
        totals[r['day']] += paise
        equity += paise
        peak = max(peak, equity)
        dd = max(dd, peak-equity)
    def sum_net(key):
        return sum(round(x[key]*100) for x in group if x[key] is not None)/100
    nets = [sum_net(k) for k in ('net', 'stress', 'delayed')] + [(equity - max(totals.values(), default=0))/100]
    priced = sum(all(r[k] is not None for k in ('net', 'stress', 'delayed')) for r in group)
    return dict(attempts=len(group), closed=sum(r['net'] is not None for r in group),
                complete=priced, dates=len(totals), net=nets[0], stress=nets[1], delayed=nets[2],
                ex_best=nets[3], drawdown=dd/100, worst=min(nets) if priced >= max(.95*len(group),30) else None)


def replay(db):
    data = list(db.candles_1m.find({'instrument': 'NIFTY', 'ts': {
        '$gte': opening_ms('2026-08-26'), '$lt': opening_ms('2026-12-18')}},
        dict.fromkeys(('ts','open','high','low','close','volume'),1)).sort('ts',1))
    frame = pd.DataFrame(data).drop(columns=['_id'])
    expiries = sorted(db.option_contracts.distinct('expiry_date', {'underlying':'NIFTY'}))
    @lru_cache(None)
    def resolve(expiry,strike,side):
        return terms(db, 'NIFTY', expiry, strike, side)
    ledger, report = [], []
    for name, sid, params in presets(db):
        df = precompute_all_indicators(frame, params)
        df['regime'] = classify_regime_series(df)
        result = run_backtest(df, PLUGINS[sid], params, instrument='NIFTY', pretrade_filters=FILTERS,
                              trade_window_start='09:25', trade_window_end='14:45')
        rows = []
        for trade in result['trades']:
            date = day(trade['entry_ts'])
            if date < '2026-09-01':
                continue
            expiry = next(e for e in expiries if e >= date)
            rows.append(dict(preset=name, **pnl(trade,expiry,resolve,db)))
        ledger.extend(rows)
        item = dict(name=name, strategy=sid, params=params,
                    selection=summary([r for r in rows if r['day'] < '2026-12-01']),
                    december=summary([r for r in rows if r['day'] >= '2026-12-01']))
        report.append(item)
        print(name[:41], item['selection'],item['december'],flush=True)
    with (HERE/'chart-comparison.csv').open('w',newline='',encoding='utf8') as f:
        w = csv.DictWriter(f,fieldnames=list(ledger[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(ledger)
    (HERE/'chart-comparison.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8')


if __name__ == '__main__':
    with MongoClient('mongodb://127.0.0.1:27017', serverSelectionTimeoutMS=3000) as client:
        replay(client.alphaforge)
