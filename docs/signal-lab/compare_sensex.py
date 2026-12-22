"""Reprice the saved SENSEX spot presets and report trading-day expiry groups."""
import csv
import json
from functools import lru_cache

import pandas as pd
from pymongo import MongoClient

from compare_chart import (HERE, FILTERS, PLUGINS, classify_regime_series, day, opening_ms,
                           pnl, precompute_all_indicators, run_backtest, summary, terms)
from app.dte import compute_dte
from app.session_spec import session_spec
from app.strategies.plugins.opening_range_regime_router import OpeningRangeRegimeRouter
from app.strategies.plugins.sensex_explosive_reversal import SensexExplosiveReversal
from app.strategies.plugins.explosive_reversal_atr import ExplosiveReversalATR


class SignalGrid:
    # Let the original plugin use its current-price branch. A single grid
    # computed from the median of the entire test period looks ahead.
    def session_precompute(self, df, params):
        extras = super().session_precompute(df, params)
        extras.pop('_sensex_er_grid', None)
        extras.pop('_explosive_reversal_atr_grid', None)
        return extras


class CausalReversal(SignalGrid, SensexExplosiveReversal):
    pass


class CausalATR(SignalGrid, ExplosiveReversalATR):
    pass


ROUTES = {s.id:s for s in [CausalReversal(), CausalATR(), OpeningRangeRegimeRouter(),
                           *(PLUGINS[x] for x in ['fibonacci_pullback','atr_sigma_router','vwap_mean_reversion'])]}


def stats(rows):
    return {period: {str(n): summary([r for r in rows if lo <= r['day'] < hi
                                      and (n=='all' or r['dte']==n)]) for n in ('all',0,1,2)}
            for period,lo,hi in [('selection','2026-09-10','2026-12-01'), ('december','2026-12-01','2026-12-19'),
                                 ('combined','2026-09-10','2026-12-19')]}


def compare(db):
    data = list(db.candles_1m.find({'instrument':'SENSEX','ts':{
        '$gte':opening_ms('2026-09-02'),'$lt':opening_ms('2026-12-19')}},
        dict.fromkeys(('ts','open','high','low','close','volume'),1)).sort('ts',1))
    frame = pd.DataFrame(data).drop(columns=['_id'])
    expiries = sorted(db.option_contracts.distinct('expiry_date',{'underlying':'SENSEX'}))

    @lru_cache(None)
    def resolve(expiry,strike,side):
        return terms(db,'SENSEX',expiry,strike,side)

    report,ledger = {},[]
    for source in db.presets.find({'config.instrument':'SENSEX'}).sort('saved_at',1):
        cfg = source['config']
        sid = cfg['strategy_id']
        if sid not in ROUTES or str(source['saved_at'])[:10] > '2026-09-08':
            continue
        ex = cfg['execution']
        assert sid not in report and ex['moneyness']=='atm' and not ex.get('dte_filter') and ex['exit_mode']=='spot_exit'
        plugin = ROUTES[sid]
        params = plugin.merged_params(cfg['params'])
        df = precompute_all_indicators(frame, params)
        df['regime'] = classify_regime_series(df)
        begin,end = ex['trade_window_start'],ex['trade_window_end']
        trades = run_backtest(df, plugin, params, instrument='SENSEX', pretrade_filters=FILTERS,
                              trade_window_start=begin,trade_window_end=end)['trades']
        rows = []
        for t in trades:
            date = day(t['entry_ts'])
            # Match the chart's regular-session scope. Keep historical bars
            # as warm-up, but do not score a short special-session entry.
            spec = session_spec(date)
            if date < '2026-09-10' or spec.open_min != 555 or spec.expected_candles != 375:
                continue
            expiry = next(e for e in expiries if e >= date)
            rows.append(dict(strategy=sid, dte=compute_dte(date,[expiry]),
                             **pnl(t,expiry,resolve,db,'SENSEX')))
        ledger.extend(rows)
        entry = dict(name=source['name'],params=params,start=begin,end=end,**stats(rows))
        report[sid]=entry
        print(sid, [(j['closed'],j['net'],j['worst']) for j in entry['selection'].values()],
              entry['december']['all']['net'],flush=True)
        (HERE/'sensex-results.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        with (HERE/'sensex-trades.csv').open('w',newline='',encoding='utf8') as f:
            w = csv.DictWriter(f,fieldnames=list(ledger[0]),lineterminator='\n')
            w.writeheader()
            w.writerows(ledger)
    assert report.keys()==ROUTES.keys()


if __name__=='__main__':
    with MongoClient('mongodb://127.0.0.1:27017',serverSelectionTimeoutMS=3000) as client:
        compare(client.alphaforge)
