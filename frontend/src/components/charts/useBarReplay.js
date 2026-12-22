import { useCallback, useEffect, useState } from "react";
import { chartAnalysisApi } from "../../lib/chartAnalysisApi";
import { instrumentIdentity } from "../../lib/chartModel";

const live = { mode: "live" };
const stepSeconds = { "1m": 60, "5m": 300 };
const validTime = time => Number.isSafeInteger(time) && time > 0;
const sameContract = (actual, expected) => actual?.instrument_key === expected.instrument_key &&
  ["expiry", "strike", "option_type"].every(key => expected[key] == null || String(actual[key]) === String(expected[key]));

function validFrame(data, contract, timeframe, cursor, end) {
  return sameContract(data?.instrument, contract) && data.timeframe === timeframe &&
    data.cursor === cursor && Number.isSafeInteger(data.clock_ms) &&
    data.clock_ms > cursor * 1000 && data.clock_ms <= (cursor + stepSeconds[timeframe]) * 1000 &&
    data.clock_ms <= Date.now() + 5000 &&
    Array.isArray(data.timeline) && data.timeline.includes(cursor) &&
    data.timeline.every((time, index) => validTime(time) && time <= end &&
      (!index || time > data.timeline[index - 1])) &&
    Array.isArray(data.bars) && data.bars.at(-1)?.time === cursor &&
    data.bars.every((bar, index) => validTime(bar?.time) && bar.time <= cursor &&
      (!index || bar.time > data.bars[index - 1].time));
}

function nextRequest(session, delta) {
  const timeline = session.frame?.timeline;
  const index = timeline?.indexOf(session.request.cursor);
  const cursor = index >= 0 && timeline[index + delta];
  return cursor && { ...session.request, cursor };
}

export default function useBarReplay(instrument, timeframe, loadedBars, { strategyIds = [], forecast = false } = {}) {
  const key = instrument?.instrument_key;
  const contract = JSON.stringify(instrumentIdentity(instrument));
  const identity = JSON.stringify([key, contract, timeframe]);
  const selectedIds = JSON.stringify([...new Set(strategyIds)].sort());
  const [saved, setSaved] = useState(live);
  const state = saved.identity === identity ? saved : live;
  const { mode, frame = null, request, playing = false, speed = 1 } = state;
  const settingsChanged = Boolean(request &&
    (JSON.stringify(request.strategyIds) !== selectedIds || request.forecast !== forecast));
  const loading = settingsChanged || Boolean(state.loading);
  const error = settingsChanged ? "" : state.error || "";
  const analysisPending = Boolean(state.frameRequest &&
    (JSON.stringify(state.frameRequest.strategyIds) !== selectedIds || state.frameRequest.forecast !== forecast));
  const fallbackTime = loadedBars?.[Math.max(0, loadedBars.length - 31)]?.time;
  const supported = Boolean(key && contract !== "null" && stepSeconds[timeframe]);
  const canOpen = supported && validTime(fallbackTime);

  useEffect(() => {
    setSaved(current => current.identity && current.identity !== identity ? live : current);
  }, [identity]);

  const open = () => {
    if (canOpen) setSaved({ mode: "picking", identity, speed });
  };
  const exit = () => setSaved(live);
  const startAt = useCallback((time, candidateBars, fromPicker = false) => {
    if (!supported || !validTime(time)) return false;
    const index = candidateBars.findIndex(bar => bar.time === time);
    if (index < 0) return false;
    const end = candidateBars[Math.min(index + 450, candidateBars.length - 1)].time;
    if (!validTime(end) || end < time) return false;
    setSaved(current => {
      if (fromPicker && (current.mode !== "picking" || current.identity !== identity)) return current;
      return { identity, mode: "replaying", speed: current.identity === identity ? current.speed : 1,
        request: { cursor: time, end, strategyIds: JSON.parse(selectedIds), forecast }, loading: true };
    });
    return true;
  }, [supported, identity, selectedIds, forecast]);
  const pick = useCallback(time => {
    if (mode === "picking" && canOpen) startAt(time, loadedBars, true);
  }, [mode, canOpen, loadedBars, startAt]);

  useEffect(() => {
    if (!request || !settingsChanged) return;
    setSaved(current => current.request === request ? { ...current,
      request: { ...request, strategyIds: JSON.parse(selectedIds), forecast },
      loading: true, playing: false, error: "" } : current);
  }, [request, settingsChanged, selectedIds, forecast]);

  useEffect(() => {
    if (!request || settingsChanged) return undefined;
    const controller = new AbortController();
    const update = patch => {
      if (!controller.signal.aborted) {
        setSaved(current => current.request === request ? { ...current, ...patch } : current);
      }
    };
    async function load() {
      try {
        const data = await chartAnalysisApi.replay(key, timeframe, request, { signal: controller.signal });
        if (!validFrame(data, JSON.parse(contract), timeframe, request.cursor, request.end)) {
          update({ error: "Replay returned an invalid candle frame.", loading: false, playing: false });
          return;
        }
        if (!controller.signal.aborted) {
          setSaved(current => {
            if (current.request !== request) return current;
            // A live candle that closes while replaying cannot extend this session.
            const timeline = current.frame?.timeline ?? data.timeline;
            return { ...current, frame: { ...data, timeline }, frameRequest: request, loading: false,
              playing: current.playing && timeline.at(-1) !== request.cursor };
          });
        }
      } catch (error) {
        const detail = error?.response?.data?.detail;
        const message = error?.response?.status === 400 && typeof detail === "string" && detail;
        update({ error: message || "Unable to load this replay candle.", loading: false, playing: false });
      }
    }
    load();
    return () => controller.abort();
  }, [key, timeframe, contract, request, settingsChanged]);

  const canBack = Boolean(request && !loading && !error && nextRequest(state, -1));
  const canForward = Boolean(request && !loading && !error && nextRequest(state, 1));

  useEffect(() => {
    if (!playing || !canForward) return undefined;
    const timer = setTimeout(() => {
      setSaved(current => current.playing && current.request === request && !current.loading
        ? { ...current, request: nextRequest(current, 1), loading: true }
        : current);
    }, 1000 / speed);
    return () => clearTimeout(timer);
  }, [playing, canForward, speed, request]);

  const step = delta => setSaved(current => {
    if (current.identity !== identity || !current.request || current.loading || current.error) return current;
    if (delta !== -1 && delta !== 1) return current;
    const next = nextRequest(current, delta);
    return next ? { ...current, request: next, loading: true, playing: false } : current;
  });
  const retry = () => setSaved(current => current.identity === identity && current.error
    ? { ...current, request: { ...current.request }, loading: true, error: "" }
    : current);
  const togglePlaying = () => setSaved(current => current.identity === identity && (current.playing ||
    (current.request && !current.loading && !current.error && nextRequest(current, 1)))
    ? { ...current, playing: !current.playing }
    : current);
  const pause = () => setSaved(current => current.identity === identity && current.playing ? { ...current, playing: false } : current);
  const setSpeed = value => {
    if ([1, 2, 4].includes(value)) {
      setSaved(current => current.identity === identity ? { ...current, speed: value } : current);
    }
  };

  return { mode, open, exit, pick, startAt, pause, chooseAgain: open, fallbackTime, fallbackBarsBack: Math.min(30, (loadedBars?.length ?? 0) - 1),
    startFallback: () => pick(fallbackTime), canOpen,
    cursor: request?.cursor ?? null, frame, analysisPending, loading, error, step, playing, togglePlaying, speed, setSpeed, canBack, canForward, retry };
}
