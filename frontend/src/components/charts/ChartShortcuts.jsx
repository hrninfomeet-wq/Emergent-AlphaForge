import { useEffect, useRef, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import InstrumentSearch from './InstrumentSearch';

const editing = 'input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="combobox"], [role="spinbutton"]';
const reserved = '.ct-panel, .chart-order-handles, .chart-replay-controls, [role="listbox"], [role="menu"], [role="slider"]';

// Dialogs and pinned inspections can live in portals outside the terminal.
export function chartDialogOpen() {
  return !!document.querySelector('dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"], [data-testid="astra-inspection"]');
}

export function chartKeyAvailable(event, terminal) {
  if (!terminal || event.defaultPrevented || event.repeat || event.isComposing || event.keyCode === 229 ||
      event.ctrlKey || event.metaKey || event.altKey || chartDialogOpen()) return false;
  const target = event.target?.closest && event.target !== document.body ? event.target : document.activeElement;
  return !target || target === document.body || (terminal.contains(target) &&
    !target.closest(editing) && !target.closest(reserved));
}

// Mounted only for the active live tile. A keyboard search never changes the
// instrument until the user explicitly chooses a result through the normal route.
export default function ChartShortcuts({ tileRef, label, onSelect, onExpand, onIndicators, indicatorsOpen }) {
  const [first, setFirst] = useState(null);
  const previousFocus = useRef(null);
  useEffect(() => {
    const handle = event => {
      if (first !== null || !chartKeyAvailable(event, tileRef.current?.closest('.chart-terminal'))) return;
      const key = event.key;
      if (key === '/' || (key === 'Escape' && indicatorsOpen)) onIndicators();
      else if (!event.shiftKey && /^[fF]$/.test(key)) onExpand();
      else if (key === '?' || /^[a-zA-Z0-9]$/.test(key)) {
        previousFocus.current = document.activeElement;
        setFirst(key === '?' ? '' : key);
      } else return;
      event.preventDefault();
    };
    document.addEventListener('keydown', handle);
    return () => document.removeEventListener('keydown', handle);
  }, [first, indicatorsOpen, onExpand, onIndicators, tileRef]);

  if (first === null) return null;
  return <Dialog.Root open onOpenChange={open => { if (!open) setFirst(null); }}>
    <Dialog.Portal container={document.fullscreenElement || document.body}>
      <Dialog.Overlay className="chart-date-jump-overlay" />
      <Dialog.Content className="chart-key-search"
        onOpenAutoFocus={event => {
          event.preventDefault();
          const input = event.target.querySelector('input');
          input.focus();
          input.setSelectionRange(first.length, first.length);
        }}
        onCloseAutoFocus={event => {
          event.preventDefault();
          // A chosen option can activate the other pane, and a new dialog
          // can already own focus by the time Radix calls this handler.
          const opener = previousFocus.current;
          if (document.activeElement === document.body && opener?.isConnected &&
              !opener.closest('[hidden], .chart-tile:not(.chart-tile-active)')) opener.focus({ preventScroll: true });
        }}>
        <header><Dialog.Title>{label}</Dialog.Title>
          <Dialog.Close aria-label="Close symbol search"><X size={16} /></Dialog.Close>
        </header>
        <Dialog.Description>Type to search · Shift+F starts with F · F fullscreen · / indicators · Esc close</Dialog.Description>
        <InstrumentSearch initialQuery={first} onSelect={item => { setFirst(null); onSelect(item); }} />
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}
