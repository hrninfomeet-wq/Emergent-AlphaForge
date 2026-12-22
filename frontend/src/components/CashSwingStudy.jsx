import React, { useRef, useState } from 'react';
import InstrumentSearch from './charts/InstrumentSearch';
import { api } from '../lib/api';
import { chartApi } from '../lib/chartApi';
import { evaluateCashSwing, expectedSessions, istDate, parseCsv } from '../lib/cashSwingStudy';

const MAX_CSV_BYTES = 1024 * 1024;

export default function CashSwingStudy() {
  const [instrument, setInstrument] = useState(null);
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const request = useRef(0);
  const upload = useRef(null);

  const clear = () => {
    request.current += 1;
    setResult(null);
    setError('');
    setBusy(false);
  };
  const select = item => {
    clear();
    if (item.kind !== 'equity' || !['NSE_EQ', 'BSE_EQ'].includes(item.segment)) {
      setInstrument(null);
      setError('Select an NSE or BSE cash equity.');
      return;
    }
    setInstrument(item);
    setFile(null);
    if (upload.current) upload.current.value = '';
  };
  const run = async () => {
    clear();
    const id = request.current;
    setBusy(true);
    try {
      if (!file && !instrument) throw Error('Select a cash equity or choose a CSV file.');
      if (file && file.size > MAX_CSV_BYTES) throw Error('CSV exceeds the 1 MB limit.');
      const now = Date.now();
      const year = Number(istDate(now).slice(0, 4));
      let sessions = null;
      let calendarWarning = '';
      try {
        const responses = await Promise.all([year, year - 1].map(y => api.marketHolidays(y)));
        const calendars = {};
        responses.forEach((response, index) => {
          const y = year - index;
          if (response.available_years?.includes(y)) calendars[y] = response.calendar;
        });
        sessions = expectedSessions(now, calendars, 150);
      } catch {
        if (!file) throw Error('Verified exchange calendar unavailable. Cannot check completed sessions.');
        calendarWarning = 'Exchange calendar unavailable. This is a manual historical study and cannot produce a watch.';
      }
      let bars;
      let incomplete = [];
      if (file) {
        bars = parseCsv(await file.text());
      } else {
        const data = await chartApi.history(instrument.instrument_key, '1d', { limit: 200 });
        if (data.instrument?.instrument_key !== instrument.instrument_key ||
            data.source === 'unavailable' || data.instrument?.volume_available === false ||
            (data.warnings || []).some(w => /unavailable/i.test(w))) {
          throw Error('Daily price or volume data is unavailable.');
        }
        bars = data.bars;
        incomplete = data.incomplete_buckets || [];
      }
      const study = evaluateCashSwing(bars, { now, incomplete, sessions });
      if (request.current === id) setResult({ ...study, calendarWarning, source: file ? `Local CSV · ${file.name}` : `Chart history · ${instrument.symbol}` });
    } catch (e) {
      if (request.current === id) setError(e.message || 'Unable to evaluate data.');
    } finally {
      if (request.current === id) setBusy(false);
    }
  };

  return <section className="lab-box" aria-label="Cash swing research">
    <h2>Cash equity swing research</h2>
    <p>One share · No leverage or expiry · Through the previous trading day</p>
    <div className="cash-select">
      <InstrumentSearch label="Search NSE or BSE cash equity" onSelect={select} />
      <p className="text-dim">{file ? `Local CSV · ${file.name}` : instrument ? `Chart history · ${instrument.symbol} (${instrument.exchange})` : 'Select an NSE or BSE cash equity'}</p>
      <details><summary>Use a local daily CSV</summary>
        <p>Include at least 51 consecutive completed sessions with date (YYYY-MM-DD), open, high, low, close and volume. Maximum size 1 MiB.</p>
        <input ref={upload} aria-label="Daily OHLCV CSV" type="file" accept=".csv,text/csv" onChange={e => {
          clear(); setFile(e.target.files?.[0] || null); setInstrument(null);
        }} />
      </details>
    </div>
    <button type="button" className="lab-run" disabled={busy || (!instrument && !file)} onClick={run}>{busy ? 'Checking…' : 'Run research'}</button>
    {error && <p role="alert">Withheld · {error}</p>}
    {result && <>
      <div role="status" className="lab-note"><strong>{result.verdict}</strong> · {result.date} · {result.source}
        {result.calendarWarning && <p>{result.calendarWarning}</p>}
      </div>
      <div className="overflow-x-auto"><table>
        <thead><tr><th>Entry condition</th><th>Observed</th><th>Threshold</th><th>Result</th></tr></thead>
        <tbody>{result.checks.map(c => <tr key={c.name}><td>{c.name}</td>
          <td>{c.value.toFixed(2)}</td><td>{c.threshold.toFixed(2)}</td>
          <td className={c.pass ? 'lab-gain' : 'text-dim'}>{c.pass ? 'Pass' : 'Wait'}</td></tr>)}</tbody>
      </table></div>
      {result.replay && <div>
        <strong>{result.replay.sessions} sessions · {result.replay.closed.length} closed trades</strong>
        {!!result.replay.closed.length && <> · ₹{result.replay.net.toFixed(2)} simulated net</>}
        <p>{result.replay.holding ? `Open in replay since ${result.replay.holding.start} at ₹${result.replay.holding.buy.toFixed(2)}. Open P&L excluded.` : 'No open replay trade.'}</p>
        <p>Exit condition on {result.date} · Close below the prior ten-session low of ₹{result.exitLow.toFixed(2)}.</p>
      </div>}
    </>}
    <p className="text-dim">The replay uses up to 150 sessions, including 50 to initialize the indicators.
      It buys at the next open when all three checks pass and sells at the next open after a close below the prior ten-session low.
      It assumes 0.25% friction per side. Fixed charges, dividends and corporate actions are excluded. Verify price adjustments before relying on a result.</p>
  </section>;
}
