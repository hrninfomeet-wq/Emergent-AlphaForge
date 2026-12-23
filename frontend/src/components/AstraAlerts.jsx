import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { journalDay, journalTime } from "../lib/s5JournalTime";
import { liveJournalUrl, matchesAstra, useAstraLive, useAstraPreferences } from "../lib/astraLive";
import { observationSource } from "../lib/astraVariants";

// First load, settings changes and reconnects cannot re-announce historical receipts.
export function newSignals(events, prefs, previous, now) {
  const result = [];
  for (const event of events) {
    if (previous.has(event.id)) continue;
    previous.add(event.id);
    if (matchesAstra(event, prefs, true) && now >= event.decision_ms && now - event.decision_ms <= 60000)
      result.push(event);
  }
  return result;
}

function chime() {
  try {
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) return;
    const ctx = new Audio();
    if (ctx.state !== "running") { ctx.close(); return; }
    const tone = ctx.createOscillator();
    const gain = ctx.createGain();
    tone.frequency.value = 740;
    gain.gain.value = 0.08;
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.18);
    tone.connect(gain).connect(ctx.destination);
    tone.onended = () => ctx.close();
    tone.start();
    tone.stop(ctx.currentTime + 0.2);
  } catch { /* Visual alerts still work when audio is unavailable. */ }
}

function Listener({ symbol, session, prefs }) {
  const { data, error } = useAstraLive({ symbol, session }, true);
  const seen = useRef(null);
  const navigate = useNavigate();
  useEffect(() => {
    if (error || data?.status !== "ENABLED") return;
    if (!seen.current) {
      seen.current = new Set(data.events.map(e => e.id));
      return;
    }
    const incoming = newSignals(data.events, prefs, seen.current, Date.now());
    for (const event of incoming) {
      const title = [symbol, event.strategy, event.strike, event.side].join(" · ");
      toast(title, {
        id: event.id, duration: 12000,
        description: observationSource(event) + " · Observation only · " + journalTime(event.decision_ms, true) + " IST",
        action: { label: "Journal", onClick: () => navigate(liveJournalUrl(event)) },
      });
    }
    if (incoming.length && prefs.sound) chime();
  }, [data, error, navigate, prefs, symbol]);
  return null;
}

export default function AstraAlerts() {
  const [prefs] = useAstraPreferences();
  const [session, setSession] = useState(() => journalDay(Date.now()));
  useEffect(() => {
    if (!prefs.alerts) return undefined;
    const day = () => setSession(journalDay(Date.now()));
    day();
    const timer = setInterval(day, 30000);
    return () => clearInterval(timer);
  }, [prefs.alerts]);
  if (!prefs.alerts || !prefs.alertStrategies.length) return null;
  return prefs.symbols.map(symbol =>
    <Listener key={symbol + session} symbol={symbol} session={session} prefs={prefs} />);
}
