import { useEffect, useId, useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { observationSource } from "../../lib/astraVariants";
import { journalTime } from "../../lib/s5JournalTime";
import AstraSignalCard from "./AstraSignalCard";
import { label } from "./astraInspection";

// Keep previews out of chart layout. Only an explicit click/tap/Enter pins a
// card with interactive links. Pointer movement over the canvas remains free.
export default function AstraSignalDock({ dockHost, statusHost, layer, model, Status, visible, replay = false }) {
  const host = useRef(null);
  const floating = useRef(null);
  const panel = useId();
  const { select, hover, hoverChip, selected, hovered, choices, signals } = layer;
  const latest = signals?.findLast(({ event }) => event.kind === "signal")?.event;
  const pinned = selected != null && (hovered == null || hovered === selected ||
    (Array.isArray(hovered) && Array.isArray(selected) && hovered.length === selected.length &&
      hovered.every((id, i) => selected[i] === id)));
  const paired = dockHost !== undefined;
  const open = visible && (!paired || (pinned && dockHost)) && !!(model || choices?.length);
  const close = () => { select(null); hover(null); hoverChip(null); };
  // A chart can occupy one narrow tile or scroll partly off screen. Anchor
  // within the viewport so a clipped tile cannot cut the stop or target off.
  const portal = dockHost || (host.current?.isConnected && (document.fullscreenElement || document.body));
  useLayoutEffect(() => {
    if (!open) return undefined;
    if (dockHost) {
      dockHost.scrollIntoView?.({ block: "nearest" });
      return undefined;
    }
    const place = () => {
      const rect = host.current.getBoundingClientRect();
      const node = floating.current;
      node.style.left = Math.max(8, Math.min(rect.left + 8, window.innerWidth - node.offsetWidth - 8)) + "px";
      node.style.top = Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - node.offsetHeight - 8)) + "px";
    };
    place();
    const resize = typeof ResizeObserver === "function" && new ResizeObserver(place);
    if (resize) resize.observe(floating.current);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      if (resize) resize.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, portal, dockHost]);
  useEffect(() => {
    if (!open && selected == null) return undefined;
    const clear = () => { select(null); hover(null); hoverChip(null); };
    const outside = event => {
      if (!host.current?.contains(event.target) && !floating.current?.contains(event.target)) clear();
    };
    const escape = event => { if (event.key === "Escape" && open) { event.preventDefault(); clear(); } };
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape, true);
    window.addEventListener("blur", clear);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape, true);
      window.removeEventListener("blur", clear);
    };
  }, [open, selected, hover, hoverChip, select]);

  const renderPanel = content => portal ? createPortal(content, portal) : content;
  const status = <Status layer={layer}>
      {latest && <button type="button" aria-controls={open ? panel : undefined}
        data-testid={replay ? "astra-replay-chip" : "astra-live-chip"}
        aria-expanded={open && model?.event.id === latest.id}
        aria-label={`Inspect ${replay ? "replay" : "observed"} ${latest.strategy} ${label(latest)} ${latest.strike} at ${journalTime(latest.decision_ms, true)} IST`}
        className={`inline-flex items-center gap-1.5 rounded border px-2 py-1 font-mono font-semibold tabular-nums focus-visible:outline focus-visible:outline-2 ${label(latest) === "Conflict"
          ? "border-sky-500/50 bg-sky-950 text-sky-200" : latest.side === "CE"
          ? "border-emerald-500/50 bg-emerald-950 text-emerald-200" : "border-rose-500/50 bg-rose-950 text-rose-200"}`}
        onMouseEnter={() => hoverChip(latest.id)} onMouseLeave={() => hoverChip(null)}
        onFocus={() => hoverChip(latest.id)} onBlur={() => hoverChip(null)}
        onClick={() => selected === latest.id ? close() : select(latest.id)}>
        <span className="whitespace-nowrap">{latest.strategy} · {label(latest)}</span>
        <span className="hidden sm:inline">{latest.strike}</span>
        <span className="hidden font-normal sm:inline">{journalTime(latest.decision_ms, true).slice(0,5)}</span>
      </button>}
    </Status>;
  return <div ref={host} className="relative">
    {statusHost === undefined ? status : statusHost && createPortal(status, statusHost)}
    {open && renderPanel(<div ref={floating} id={panel} data-testid="astra-inspection" data-pinned={pinned}
      className={paired ? "pair-inspection" : `fixed z-[120] max-h-[min(90dvh,460px)] w-[330px] max-w-[calc(100vw-16px)] overscroll-contain rounded-lg ${pinned ? "overflow-y-auto" : "pointer-events-none overflow-hidden"}`}>
      {model ? <AstraSignalCard docked={paired} key={model.event.id} model={pinned ? model : { ...model, preview: true, links: [] }}
        onClose={pinned ? close : undefined} /> :
        <div className="space-y-1 rounded-lg border border-slate-600 bg-slate-900 p-3 text-xs text-slate-100">
          <strong>Shared point · {pinned ? "Choose a signal" : "Click the marker to inspect"}</strong>
          {choices.map(({ event }) => <button key={event.id} type="button" disabled={!pinned}
            className="block w-full rounded bg-slate-800 px-2 py-1 text-left hover:bg-slate-700"
            onClick={() => { hover(null); select(event.id); }}>
            {event.strategy} · {label(event)} · {event.strike} {replay ? "Replay" : observationSource(event)}
            {event.strategy === "S7" && ` · ${event.side} · ${journalTime(event.decision_ms, true)} IST`}
          </button>)}
          {pinned && <button type="button" onClick={close}>Close</button>}
        </div>}
    </div>)}
  </div>;
}
