import { RotateCcw, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { DEFAULTS, INPUTS, STRATEGIES } from "@/lib/astraReplay";
import { fmtNum } from "@/lib/fmt";
import AstraProfiles from "./AstraProfiles";

export const selectClass = "rounded-md border border-input bg-background px-2 h-8 text-xs text-foreground focus-visible:ring-1 focus-visible:ring-ring";

export default function AstraReplaySettings({ settings, setSettings, builder = false }) {
  const change = (key, value) => setSettings(previous => ({ ...previous, [key]: value }));
  const windows = settings.no_entry;
  return <>
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Strategies">
      <span className="mr-1 font-medium">Strategies</span>
      {STRATEGIES.map(id => {
        const checked = settings.enabled.includes(id);
        return <label key={id} className={`flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 font-mono ${checked ? "border-primary/50 bg-primary/10 text-primary" : "border-border"}`}>
          <input type="checkbox" className="accent-primary" checked={checked}
            onChange={() => change("enabled", checked ? settings.enabled.filter(key => key !== id) : [...settings.enabled, id])} />{id}
        </label>;
      })}
    </div>
    <details className="rounded-md border border-border">
      <summary className="cursor-pointer p-2.5 font-medium">Risk, costs and timing
        <span className="ml-3 font-normal text-muted-foreground">₹{fmtNum(settings.capital)} · {settings.risk_pct}% risk · {settings.max_positions} max positions</span>
      </summary>
      <div className="space-y-3 border-t border-border p-3">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {INPUTS.map(([key, name, min, max, step]) => <label key={key} className="text-muted-foreground">{name}
            <Input className="mt-1 h-8 font-mono text-foreground md:text-xs invalid:border-destructive" type="number"
              min={min} max={max} required step={step || "any"} title={`${min} to ${max}`}
              value={settings[key]} onChange={e => change(key, e.target.value === "" ? "" : Number(e.target.value))} />
          </label>)}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2"><input type="checkbox" checked={settings.dead_zone}
            onChange={e => change("dead_zone", e.target.checked)} />Dead zone filter</label>
          <span className="font-medium">No entry (IST)</span>
          {windows.map((pair, i) => <div className="flex items-center gap-1" key={i}>
            {pair.map((value, n) => <input key={n} type="time" className={selectClass}
              aria-label={`No entry ${i + 1} ${n ? "end" : "start"}`} value={value}
              onChange={e => change("no_entry", windows.map((old, j) => i === j ? old.map((v, k) => n === k ? e.target.value : v) : old))} />)}
            <Button type="button" size="icon" variant="ghost" aria-label={`Remove window ${i + 1}`}
              onClick={() => change("no_entry", windows.filter((_, j) => i !== j))}><Trash2 /></Button>
          </div>)}
          <Button type="button" size="sm" variant="outline" disabled={windows.length >= 12} onClick={() => change("no_entry", [...windows, ["12:00", "12:30"]])}>Add window</Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setSettings(DEFAULTS)}><RotateCcw />Reset settings</Button>
        </div>
      </div>
    </details>
    <AstraProfiles settings={settings} setSettings={setSettings} builder={builder} />
  </>;
}
