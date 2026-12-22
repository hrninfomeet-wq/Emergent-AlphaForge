"""Reconcile the two historical labels, then check later entries day by day."""
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys

from pymongo import MongoClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'backend'))
from app import chart_atr_sigma as sigma
from app.chart_analysis import research_strategies
from app.chart_strategy_ledger import session_times
from app.nse_calendar import trading_days_in_range
from verify_gap import net

IST = timezone(timedelta(hours=5, minutes=30))
INSTRUMENT = dict(kind='index', instrument_key='NSE_INDEX|Nifty 50')


def verify_prices(db, rows, symbol='NIFTY'):
    totals = Counter()
    for row in rows:
        day = row['day']
        query = dict(underlying=symbol, expiry_date=row['expiry'], side=row['side'], strike=int(row['strike']))
        contract, = list(db.option_contracts.find(query))
        lot = contract['lot_size']
        token = contract['instrument_key'].split('|')[1]
        def minute(field):
            t = datetime.fromisoformat(day + 'T' + row[field]).replace(tzinfo=IST)
            return int(t.timestamp())*1000
        start, end = minute('signal'), minute('exit')
        bars = {r['ts']: r for r in db.options_1m.find(dict(query, ts={'$in': [
            start, start+60000, end+60000, start+120000, end+120000]}))}
        if not row['net']:
            assert any(s not in bars or bars[s]['volume'] < lot for s in (start, start+60000, end+60000))
            continue
        assert bars[start]['volume'] >= lot and bars[start]['instrument_key'].split('|')[1] == token
        for field, lag, bp in [('net',60000,50), ('stress',60000,100), ('delayed',120000,50)]:
            if not row[field]:
                assert any(s not in bars or bars[s]['volume'] < lot for s in (start+lag, end+lag))
                continue
            assert all(bars[s]['instrument_key'].split('|')[1] == token and bars[s]['volume'] >= lot
                       for s in (start+lag,end+lag))
            buy = Decimal(str(bars[start+lag]['open']))
            sell = Decimal(str(bars[end+lag]['open']))
            amount = net(day,symbol,lot,buy,sell,bp)[3]
            assert amount == Decimal(row[field]), (row, field, amount)
            totals[day < '2026-12-01', field] += amount
    print('Repriced', symbol, 'selection and December', totals, flush=True)


def verify(db):
    saved = db.presets.find_one({'name': sigma.PROFILE['name']})['config']
    assert saved['params'] == sigma.PARAMS
    for identity in ('4cef93ad-95e7-4e2c-bd63-9ae3b9846daa', '1333e0ac-f3f9-4013-9d48-b0844c9960b8'):
        run = db.backtest_runs.find_one({'id': identity})
        assert run['params_applied'] == saved['params']
        cfg = run['config']
        for k in ('trade_window_start', 'trade_window_end'):
            assert cfg[k] == saved['execution'][k]
        assert set(cfg['pretrade_filters']['allowed_regimes']) == sigma.REGIMES
        assert cfg['pretrade_filters']['min_confidence_score'] == 60
        options = run['option_backtest']
        portfolio = options['portfolio']
        start = peak = equity = Decimal(str(portfolio['starting_capital']))
        dd = 0
        for r in options['trades']:
            assert r['status'] == 'PAIRED' and r['lots'] == 5
            equity += Decimal(str(r['gross_option_pnl_value'])) - Decimal(str(r['total_charges']))
            peak = max(peak, equity)
            dd = min(dd, (equity/peak - 1)*100)
        assert round(dd, 3) == Decimal(str(portfolio['max_drawdown_pct']))
        assert equity - start == Decimal(str(portfolio['net_pnl_value']))
        print(identity[:8], len(options['trades']), equity-start, 'return', round((equity/start-1)*100,3),
              'drawdown', round(dd,3), flush=True)

    with (HERE / 'chart-comparison.csv').open(encoding='utf8') as f:
        rows = [r for r in csv.DictReader(f) if r['preset'] == sigma.PROFILE['name']]
    verify_prices(db, rows)
    verify_markers(db, rows, 'NIFTY', INSTRUMENT, sigma.ID, '2026-09-01', '2026-12-17')


def verify_markers(db, rows, symbol, instrument, sid, first, last):
    expected = Counter((r['day'], r['signal'], r['side']) for r in rows)
    assert expected
    got = Counter()
    days = 0
    fields = dict.fromkeys(('ts', 'open', 'high', 'low', 'close', 'volume'),1)
    fields['_id'] = 0
    for date in trading_days_in_range(first, last):
        start, end, _ = session_times(date)
        prior = db.candles_1m.find({'instrument':symbol,'ts':{'$lt':start*1000}},fields).sort('ts',-1).limit(400)
        today = db.candles_1m.find({'instrument':symbol,'ts':{'$gte':start*1000,'$lt':end*1000}},fields).sort('ts',1)
        bars = list(reversed(list(prior))) + list(today)
        for row in bars:
            row['time'] = row.pop('ts') // 1000
        strategy, = research_strategies(bars, instrument, [sid], start)
        days += 1
        for marker in strategy['signals']:
            got[date, datetime.fromtimestamp(marker['time'],IST).strftime('%H:%M'),marker['direction']] += 1
    print(days, 'sessions', sum(expected.values()), 'engine signals', sum(got.values()), 'chart signals')
    assert expected == got, (expected-got,got-expected)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled.')
    with MongoClient('mongodb://127.0.0.1:27017', serverSelectionTimeoutMS=3000) as client:
        verify(client.alphaforge)
