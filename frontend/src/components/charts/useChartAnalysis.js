import { useCallback, useEffect, useMemo, useState } from "react";
import { chartAnalysisApi as api } from "../../lib/chartAnalysisApi";
import { instrumentIdentity } from "../../lib/chartModel";
import { defaultAnalysisSettings, normalizeAnalysisSettings } from "../../lib/chartAnalysisSettings";

const idle = { data: null, error: "", receivedAt: 0, loading: false };
const validClock = value => Number.isSafeInteger(value) && value > 0 && value <= Date.now() + 5000;
const sameInstrument = (actual, expected) => actual?.instrument_key === expected?.instrument_key &&
  ["expiry", "strike", "option_type"].every(name => expected?.[name] == null || String(actual?.[name]) === String(expected[name]));

// One in-flight request per identity. A hidden tab resumes on visibility or reconnect.
export function useResearchRequest(identity, read, interval, message) {
  const [saved, setSaved] = useState(null);
  useEffect(() => {
    if (!identity) return undefined;
    const controller = new AbortController();
    let timer, busy = false, complete = false, failures = 0;
    setSaved({ identity, ...idle, loading: true });
    const poll = async () => {
      if (controller.signal.aborted || busy || complete || document.hidden) return;
      clearTimeout(timer);
      busy = true;
      try {
        const data = await read(controller.signal);
        if (controller.signal.aborted) return;
        setSaved({ identity, data, error: "", loading: false, receivedAt: Date.now() });
        failures = 0;
        complete = !interval;
      } catch (error) {
        if (controller.signal.aborted) return;
        failures++;
        setSaved(old => ({ ...(old?.identity === identity ? old : idle), identity, loading: false,
          error: error.message === "Analysis identity mismatch" ? error.message : message }));
      } finally {
        busy = false;
        if (!controller.signal.aborted && !complete) {
          const delay = typeof interval === "function" ? interval() : interval;
          timer = setTimeout(poll, failures ? Math.min(30000, 2000 * 2 ** Math.min(failures - 1, 4)) : delay);
        }
      }
    };
    poll();
    document.addEventListener("visibilitychange", poll);
    window.addEventListener("online", poll);
    return () => {
      controller.abort(); clearTimeout(timer);
      document.removeEventListener("visibilitychange", poll);
      window.removeEventListener("online", poll);
    };
  }, [identity, read, interval, message]);
  return identity && saved?.identity === identity ? saved : { ...idle, loading: Boolean(identity) };
}

export default function useChartAnalysis(instrument, timeframe, suppliedSettings, { paused = false } = {}) {
  const settings = normalizeAnalysisSettings(suppliedSettings) || defaultAnalysisSettings();
  const key = instrument?.instrument_key || "";
  const contract = JSON.stringify(instrumentIdentity(instrument || {}));
  const subject = key && JSON.stringify([contract, timeframe]);
  const readCatalog = useCallback(async signal => {
    const data = await api.catalog(key, timeframe, { signal });
    if (!sameInstrument(data?.instrument, JSON.parse(contract)) || data.timeframe !== timeframe ||
        !Array.isArray(data.overlays) || !Array.isArray(data.strategies)) throw Error("Analysis identity mismatch");
    return data;
  }, [key, contract, timeframe]);
  const catalog = useResearchRequest(subject, readCatalog, 0, "Strategy catalogue unavailable. Retrying…");
  const selection = settings.strategyIds.filter(id => catalog.data?.strategies.some(item => item.id === id && item.available)).sort().join(",");
  const ids = useMemo(() => selection ? selection.split(",") : [], [selection]);
  const enabled = !paused && (settings.forecast || ids.length > 0 || Object.values(settings.overlays).some(Boolean));
  const forecast = settings.forecast;
  const observeIdentity = subject && enabled && JSON.stringify([subject, selection, forecast]);
  const readAnalysis = useCallback(async signal => {
    const data = await api.observe(key, timeframe, { strategyIds: ids, forecast }, { signal });
    const statuses = data?.strategies ?? (ids.length === 1 && data?.strategy?.id ? [data.strategy] : []);
    if (!sameInstrument(data?.instrument, JSON.parse(contract)) || data.timeframe !== timeframe ||
        !Array.isArray(statuses) || ids.length !== statuses.length || !ids.every(id => statuses.some(item => item.id === id))) {
      throw Error("Analysis identity mismatch");
    }
    if (!validClock(data.as_of_ms) || !Array.isArray(data.warnings) || !data.overlays ||
        typeof data.overlays !== "object" || Array.isArray(data.overlays)) throw Error("Invalid analysis response");
    return { ...data, strategies: statuses };
  }, [key, timeframe, contract, ids, forecast]);
  const research = useResearchRequest(observeIdentity, readAnalysis, 5000, "Analysis refresh unavailable. Retrying…");
  const ledgerSubject = !paused && subject && selection && JSON.stringify([key, selection]);
  const [paging, setPaging] = useState({ subject: "", cursors: [] });
  const cursors = paging.subject === ledgerSubject ? paging.cursors : [];
  const cursor = cursors.at(-1) ?? null;
  const ledgerIdentity = ledgerSubject && JSON.stringify([ledgerSubject, cursor]);
  const readLedger = useCallback(async signal => {
    const data = await api.results(key, ids, { signal, before: cursor });
    const receipts = data?.session_records ?? (cursor ? [] : data?.records);
    if (data?.instrument_key !== key || !validClock(data.as_of_ms) ||
        ![data.records, data.active, data.summary, receipts].every(Array.isArray) ||
        ![...data.records, ...data.active, ...receipts].every(row => row.instrument_key === key && ids.includes(row.strategy_id)) ||
        !data.summary.every(row => ids.includes(row.strategy_id))) throw Error("Analysis identity mismatch");
    return { ...data, session_records: receipts };
  }, [key, ids, cursor]);
  const ledger = useResearchRequest(ledgerIdentity, readLedger, 5000, "Signal ledger unavailable. Retrying…");
  const next = ledger.data?.next_cursor;
  const nextPage = () => { if (next && !cursors.includes(next)) setPaging({ subject: ledgerSubject, cursors: [...cursors, next] }); };
  const previousPage = () => setPaging({ subject: ledgerSubject, cursors: cursors.slice(0, -1) });
  const stale = request => Boolean(request.data && (request.error || Date.now() - request.receivedAt >= 15000 || Date.now() - request.data.as_of_ms >= 15000));
  return { ...research, enabled, stale: stale(research), catalog: catalog.data, catalogError: catalog.error,
    catalogLoading: catalog.loading, strategyIds: ids, ledger: { ...ledger, stale: stale(ledger),
      nextPage, previousPage, hasPrevious: cursors.length > 0, hasNext: Boolean(next) } };
}
