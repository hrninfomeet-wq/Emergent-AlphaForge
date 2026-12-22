import * as Dialog from "@radix-ui/react-dialog";
import { CalendarClock } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import "./ChartDateJump.css";

const IST_OFFSET_MS = (5 * 60 + 30) * 60 * 1000;

function istInputValues(utcMs) {
  const iso = new Date(utcMs + IST_OFFSET_MS).toISOString();
  return { date: iso.slice(0, 10), time: iso.slice(11, 16) };
}

export function parseChartDateJump(date, time, now = Date.now()) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) {
    throw new Error("Enter a valid date and time in IST.");
  }
  const utcMs = Date.parse(`${date}T${time}:00+05:30`);
  if (!Number.isFinite(utcMs) || istInputValues(utcMs).date !== date) {
    throw new Error("Enter a valid date in IST.");
  }
  if (utcMs > now) throw new Error("Choose a date and time at or before now in IST.");
  return utcMs / 1000;
}

export default function ChartDateJump({ timeframe, referenceTime, onJump, onOpen }) {
  const trigger = useRef(null);
  const pending = useRef(null);
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState({ date: "", time: "" });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const dateOnly = timeframe === "1d" || timeframe === "1w";
  const canReplay = timeframe === "1m" || timeframe === "5m";

  useEffect(() => () => pending.current?.abort(), []);

  function changeOpen(nextOpen) {
    setOpen(nextOpen);
    setError("");
    if (nextOpen) {
      const now = Date.now();
      const reference = Number.isFinite(referenceTime) ? referenceTime * 1000 : now;
      setValues(istInputValues(Math.min(reference, now)));
      onOpen?.();
    } else {
      pending.current?.abort();
      pending.current = null;
      setLoading(false);
    }
  }

  function changeField(event) {
    const { name, value } = event.target;
    setValues(current => ({ ...current, [name]: value }));
    setError("");
  }

  async function jump(action) {
    if (pending.current) return;
    let at;
    try {
      at = parseChartDateJump(values.date, dateOnly ? "00:00" : values.time);
    } catch (error) {
      setError(error.message);
      return;
    }

    const request = new AbortController();
    pending.current = request;
    setError("");
    setLoading(true);
    try {
      await onJump(at, action, { signal: request.signal });
      if (!request.signal.aborted) {
        pending.current = null;
        changeOpen(false);
      }
    } catch (error) {
      if (!request.signal.aborted) {
        pending.current = null;
        setLoading(false);
        setError(error?.message || "Unable to load the candle.");
      }
    }
  }

  const portal = trigger.current?.closest(".chart-surface");
  return (
    <Dialog.Root open={open} onOpenChange={changeOpen}>
      <Dialog.Trigger asChild>
        <button ref={trigger} type="button" className="chart-date-jump-trigger" aria-label="Go to date & time" title="Go to date & time">
          <CalendarClock size={15} aria-hidden="true" />Go to date &amp; time
        </button>
      </Dialog.Trigger>
      <Dialog.Portal container={portal}>
        <Dialog.Overlay className="chart-date-jump-overlay" />
        <Dialog.Content className="chart-date-jump-dialog" aria-modal="true">
          <Dialog.Title>{dateOnly ? "Go to date" : "Go to date & time"}</Dialog.Title>
          <Dialog.Description>India Standard Time (IST)</Dialog.Description>
          <form onSubmit={event => { event.preventDefault(); void jump("view"); }} noValidate>
            <div className="chart-date-jump-fields">
              <label>Date <input name="date" type="date" value={values.date} onChange={changeField} disabled={loading} required /></label>
              {!dateOnly && <label>Time <input name="time" type="time" value={values.time} onChange={changeField} disabled={loading} required /></label>}
            </div>
            {loading && <p role="status">Loading candle…</p>}
            {error && <p className="chart-date-jump-error" role="alert">{error}</p>}
            <div className="chart-date-jump-actions">
              <Dialog.Close asChild><button type="button">Cancel</button></Dialog.Close>
              <button type="submit" disabled={loading}>View candle</button>
              {canReplay && <button type="button" onClick={() => jump("replay")} disabled={loading}>Start replay</button>}
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
