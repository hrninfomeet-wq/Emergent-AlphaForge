import { useEffect, useState } from "react";
import { Check, RotateCw } from "lucide-react";
import { apiClient } from "../../lib/api";
import { STRATEGIES } from "../../lib/astraReplay";
import { useAstraPreferences } from "../../lib/astraLive";
import { strategyNames } from "../../lib/astraVariants";
import { journalTime } from "../../lib/s5JournalTime";
import "./astraSessionStrategies.css";

const path = "/option-engine/lab/strategy-session";

function valid(data) {
  return /^\d{4}-\d{2}-\d{2}$/.test(data?.session) && Number.isInteger(data.revision) &&
    [data.active, data.selected].every(a => Array.isArray(a) && a.every(n => STRATEGIES.includes(n)));
}

const day = iso => new Date(iso + "T12:00:00+05:30").toLocaleDateString("en-GB",
  { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" });

function Editor() {
  const [prefs, update] = useAstraPreferences();
  const [info, setInfo] = useState(null);
  const [draft, setDraft] = useState([]);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState("");
  const [reload, setReload] = useState(0);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let current = true;
    setInfo(null);
    setFailure("");
    setSaved(false);
    async function read() {
      try {
        const { data } = await apiClient.get(path, { timeout: 5000 });
        if (!valid(data)) throw new Error();
        if (current) { setInfo(data); setDraft(data.selected); }
      } catch {
        if (current) setFailure("Session settings unavailable.");
      }
    }
    read();
    return () => { current = false; };
  }, [reload]);

  const edit = values => { setDraft(values); setSaved(false); };
  const dirty = info && STRATEGIES.some(n => draft.includes(n) !== info.selected.includes(n));
  async function apply() {
    if (!dirty || saving || failure) return;
    setSaving(true);
    try {
      const { data } = await apiClient.post(path,
        { session: info.session, revision: info.revision, enabled: draft }, { timeout: 5000 });
      if (!valid(data) || data.session !== info.session) throw new Error();
      setInfo(data);
      setDraft(data.selected);
      setSaved(true);
    } catch (err) {
      setFailure(err.response?.status === 409 ? "Session changed. Reload to see the latest selection."
        : "Save unconfirmed. Reload to check the selection.");
    } finally { setSaving(false); }
  }

  return <section className="astra-session" aria-label="ASTRA session strategies">
    <div className="astra-session-title"><strong>ASTRA strategies</strong>
      {info && <span>{day(info.session)} · {draft.length}/{STRATEGIES.length}</span>}
    </div>
    {failure && <div role="alert">{failure} <button type="button" onClick={() => setReload(n => n+1)}>
      <RotateCw size={13} aria-hidden="true" /> Reload</button></div>}
    {!info && !failure && <span role="status">Loading session…</span>}
    {info && <>
      <p>Choose which strategies can issue new signals for NIFTY and SENSEX this session.</p>
      <div className="astra-session-choices">
        {STRATEGIES.map(n => <button type="button" key={n} aria-pressed={draft.includes(n)}
          disabled={saving || !!failure} onClick={() => edit(STRATEGIES.filter(k => k === n ? !draft.includes(k) : draft.includes(k)))}>
          <span>{n}</span>{strategyNames[n]}<Check size={13} strokeWidth={2.5} aria-hidden="true" />
        </button>)}
      </div>
      <div className="astra-session-bottom">
        <button disabled={saving || !!failure} type="button" onClick={() => edit(STRATEGIES)}>All</button>
        <button disabled={saving || !!failure} type="button" onClick={() => edit([])}>None</button>
        <button className="astra-session-apply" type="button" disabled={!dirty || saving || !!failure}
          onClick={apply}>{saving ? "Saving…" : draft.length ? "Apply to session" : "Pause all signals"}</button>
      </div>
      <p role="status">{failure ? "" : dirty ? (info.preopen ? "Applies at session open." : "Applies from the next minute.")
        : info.effective_ms && info.effective_ms > Date.now() ? "Saved for " + journalTime(info.effective_ms, false) + " IST."
        : saved && info.preopen ? "Saved for session open. Resets to all six next session."
        : (saved ? "Saved. " : "") + (draft.length ? "Resets to all six next session." : "New ASTRA signals paused for this session.")}</p>
      <p>Earlier signals stay on the chart. Research continues for all six. S3 pullback stays in shadow mode.</p>
    </>}
    <label className="mt-2 flex items-center gap-2 border-t border-slate-700 pt-2 text-violet-200">
      <input type="checkbox" checked={prefs.adaptiveMarkers}
        onChange={e => update({ adaptiveMarkers: e.target.checked })} />
      S7 · {strategyNames.S7} · SENSEX shadow markers only
    </label>
    <p>Changes appear immediately on ASTRA Live charts in this browser. S7 never sends alerts or orders.</p>
    {prefs.adaptiveMarkers && (!prefs.symbols.includes("SENSEX") || prefs.mode !== "all") &&
      <p>To see S7, select SENSEX and Both sources in <a className="underline" href="/journal?lane=astra">Filters and alerts</a>.</p>}
  </section>;
}

export default function AstraSessionStrategies({ compact = false }) {
  const [open, setOpen] = useState(false);
  if (!compact) return <Editor />;
  return <details className="astra-session-classic" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>ASTRA strategies</summary>
    {open && <Editor />}
  </details>;
}
