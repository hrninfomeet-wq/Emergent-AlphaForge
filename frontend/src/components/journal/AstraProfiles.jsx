import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { DEFAULT_PRIORITY, validSettings } from "@/lib/astraReplay";

const KEY = "astra:profiles:v1";
const LIMIT = 50;
const NAME_LENGTH = 48;
const validName = name => typeof name === "string" && name.length > 0 && name.length <= NAME_LENGTH && name.trim() === name;
const label = row => `${row.name} · v${row.version}`;

function readLibrary() {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (raw === null) return { raw, rows: [] };
    if (raw.length > 128 * 1024) return null;
    const rows = JSON.parse(raw);
    if (!Array.isArray(rows) || rows.length > LIMIT) return null;
    const versions = new Map();
    for (const row of rows) {
      if (!validName(row?.name) || Object.keys(row).length !== 3 || !validSettings(row.settings) ||
          row.version !== (versions.get(row.name) || 0) + 1) return null;
      versions.set(row.name, row.version);
    }
    return { raw, rows };
  } catch {
    return null;
  }
}

export default function AstraProfiles({ settings, setSettings, builder = false }) {
  const panel = useRef(null);
  const [library, setLibrary] = useState(readLibrary);
  const [selected, setSelected] = useState("");
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const rows = library?.rows || [];
  const profile = rows[selected];
  const order = settings.priority || DEFAULT_PRIORITY;

  useEffect(() => {
    if (builder) {
      panel.current.open = true;
    } else if (window.location.hash === "#astra-profiles") {
      panel.current.open = true;
      panel.current.scrollIntoView?.({ block: "nearest" });
    }
  }, [builder]);

  function move(index, by) {
    const priority = [...order];
    [priority[index], priority[index + by]] = [priority[index + by], priority[index]];
    setSettings({ ...settings, priority });
    setMessage("");
  }

  // A second tab may have changed the list. Never apply a different row at a stale index.
  function unchanged() {
    const latest = readLibrary();
    if (latest && latest.raw === library?.raw) return true;
    setLibrary(latest);
    setSelected("");
    setMessage(latest ? "Profiles changed in another tab. Review the list and try again." : "");
    return false;
  }

  function write(next, selection, notice) {
    if (!unchanged()) return;
    try {
      const raw = JSON.stringify(next);
      window.localStorage.setItem(KEY, raw);
      setLibrary({ raw, rows: next });
      setSelected(selection);
      setMessage(notice);
    } catch {
      setMessage("Could not save changes in this browser. Your replay inputs are still available.");
    }
  }

  function save() {
    const key = name.trim();
    const row = { name: key, version: rows.filter(r => r.name === key).length + 1, settings };
    write([...rows, row], String(rows.length), `Saved ${label(row)} in this browser.`);
  }

  function remove() {
    if (window.confirm(`Delete every saved version of “${profile.name}” from this browser? Current replay inputs stay unchanged.`)) {
      write(rows.filter(r => r.name !== profile.name), "", `Deleted “${profile.name}”.`);
    }
  }

  return <details ref={panel} id="astra-profiles" className="scroll-mt-4 rounded-md border border-border">
    <summary className="cursor-pointer p-2.5 font-medium">
      Replay profiles and priority
      <span className="ml-3 font-mono font-normal text-muted-foreground">{order.join(" › ")}</span>
    </summary>
    <div className="space-y-3 border-t border-border p-3">
      <p className="text-muted-foreground">Research only. Save the enabled strategies, priority, risk, costs and timing in this browser. Load a version to edit replay inputs. Live observation stays unchanged.</p>
      <div className="flex flex-wrap items-center gap-2">
        <strong>Priority · highest first</strong>
        <span className="text-muted-foreground">Disabled strategies keep their place.</span>
        <Button type="button" size="sm" variant="ghost" disabled={!settings.priority} onClick={() => {
          const next = { ...settings };
          delete next.priority;
          setSettings(next);
          setMessage("");
        }}>Default order</Button>
      </div>
      <ol aria-label="Replay strategy priority" className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {order.map((key, index) => <li key={key} className="flex items-center gap-1 rounded-md border border-border px-2">
          <span className="text-muted-foreground">{index + 1}</span>
          <span className={settings.enabled.includes(key) ? "font-mono text-primary" : "font-mono text-muted-foreground"}>{key}</span>
          <button type="button" aria-label={`Move ${key} higher`} disabled={!index} onClick={() => move(index, -1)}
            className="ml-auto rounded p-1.5 hover:bg-muted disabled:opacity-25"><ChevronUp size={14} /></button>
          <button type="button" aria-label={`Move ${key} lower`} disabled={index === order.length - 1} onClick={() => move(index, 1)}
            className="rounded p-1.5 hover:bg-muted disabled:opacity-25"><ChevronDown size={14} /></button>
        </li>)}
      </ol>
      {!library ? <p role="status" className="text-warning">Saved profiles are unavailable or invalid. Nothing was applied or overwritten.</p> : <>
        <div className="flex flex-wrap items-center gap-2">
          <Input aria-label="Replay profile name" placeholder="Profile name" maxLength={NAME_LENGTH}
            className="h-8 w-52 md:text-xs" value={name} onChange={e => setName(e.target.value)} />
          <Button type="button" variant="outline" size="sm" onClick={save}
            disabled={!validName(name.trim()) || !validSettings(settings) || rows.length >= LIMIT}>Save version</Button>
          <span className="text-muted-foreground">{rows.length} of {LIMIT} versions</span>
        </div>
        {rows.length > 0 && <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Saved replay version" value={selected} className="h-8 max-w-full rounded-md border border-input bg-background px-2" onChange={e => {
            setSelected(e.target.value);
            setName(rows[e.target.value]?.name || "");
            setMessage("");
          }}>
            <option value="">Choose saved version</option>
            {rows.map((row, i) => <option key={i} value={i}>{label(row)}</option>).reverse()}
          </select>
          <Button type="button" size="sm" disabled={!profile} onClick={() => {
            if (!unchanged()) return;
            setSettings(profile.settings);
            setMessage(`Loaded ${label(profile)}. ${builder ? "Save edits as a new version." : "Run replay to evaluate these inputs."}`);
          }}>Load settings</Button>
          <Button type="button" size="sm" variant="ghost" disabled={!profile} onClick={remove}>Delete profile</Button>
        </div>}
      </>}
      {message && <p role="status" className="text-muted-foreground">{message}</p>}
    </div>
  </details>;
}
