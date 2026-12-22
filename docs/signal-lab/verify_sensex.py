"""Independently check the SENSEX preset, trading dates, prices and chart decisions."""
import csv
from decimal import Decimal
import json
from pymongo import MongoClient

from verify_chart import HERE, verify_prices, verify_markers, trading_days_in_range
from app.chart_sensex_fibonacci import ID, PARAMS, PROFILE


def verify(db):
    preset = db.presets.find_one({'name':PROFILE['name']})
    assert preset['config']['params'] == PARAMS
    run = db.backtest_runs.find_one({'id':'bc9b7b53-19aa-4e1f-9abb-dc8ed0a9129b'})
    assert run['params_applied'] == PARAMS
    ob = run['option_backtest']
    peak = balance = Decimal('200000')
    dd = 0
    for t in ob['trades']:
        assert t['status']=='PAIRED' and t['lots']==5
        balance += Decimal(str(t['gross_option_pnl_value'])) - Decimal(str(t['total_charges']))
        peak = max(peak,balance)
        dd = min(dd,(balance/peak-1)*100)
    assert balance == Decimal(str(ob['portfolio']['ending_equity']))
    assert round(dd,3) == Decimal(str(ob['portfolio']['max_drawdown_pct']))
    print(len(ob['trades']), balance, round((balance/200000-1)*100,3), round(dd,3),flush=True)
    with (HERE/'sensex-trades.csv').open(encoding='utf8') as f:
        rows = list(csv.DictReader(f))
    expiries = sorted(db.option_contracts.distinct('expiry_date',{'underlying':'SENSEX'}))
    for r in rows:
        assert r['expiry'] == next(e for e in expiries if e >= r['day'])
        assert len(trading_days_in_range(r['day'],r['expiry'])) - 1 == int(r['dte'])
    report = json.loads((HERE/'sensex-results.json').read_text(encoding='utf8'))
    for sid, data in report.items():
        for period, lo, hi in [('selection','2026-09-10','2026-12-01'),('december','2026-12-01','2026-12-19')]:
            for group, stats in data[period].items():
                sample = [r for r in rows if r['strategy']==sid and lo<=r['day']<hi and group in ('all',r['dte'])]
                assert len(sample)==stats['attempts']
                for col in ('net','stress','delayed'):
                    assert sum(Decimal(x[col] or 0) for x in sample) == Decimal(str(stats[col]))
    print(len(rows), 'attempts. All DTE dates and sums agree.',flush=True)
    verify_prices(db,rows,'SENSEX')
    verify_markers(db,[r for r in rows if r['strategy']=='fibonacci_pullback'],'SENSEX',
                   dict(kind='index',instrument_key='BSE_INDEX|SENSEX'),ID,'2026-09-10','2026-12-18')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    with MongoClient('mongodb://127.0.0.1:27017',serverSelectionTimeoutMS=3000) as client:
        verify(client.alphaforge)
