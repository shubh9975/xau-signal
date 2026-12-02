import { type ReactNode, useState } from "react";

/** Pure toggle (exported for tests). */
export const toggleOpen = (open: boolean): boolean => !open;

const read = (key: string | undefined, fallback: boolean): boolean => {
  if (!key) return fallback;
  try {
    const v = localStorage.getItem(`xau.panel.${key}`);
    return v == null ? fallback : v === "1";
  } catch { return fallback; }
};

/** A collapsible block. Children are NOT rendered while closed. `storageKey` remembers the choice per browser.
 *  `panel` draws a titled sidebar panel header; otherwise it is an inline "▸ label" Details toggle. */
export function Collapsible({ title, defaultOpen = false, storageKey, panel = false, hint, children }: {
  title: string; defaultOpen?: boolean; storageKey?: string; panel?: boolean; hint?: string; children: ReactNode;
}) {
  const [open, setOpen] = useState(() => read(storageKey, defaultOpen));
  const flip = () => setOpen((o) => {
    const n = toggleOpen(o);
    if (storageKey) { try { localStorage.setItem(`xau.panel.${storageKey}`, n ? "1" : "0"); } catch { /* ignore */ } }
    return n;
  });
  const btn = (
    <button type="button" onClick={flip} aria-expanded={open}
      className={panel ? "flex w-full items-center gap-2 px-3 py-1.5 text-left text-[11px] font-medium uppercase tracking-wider text-sub"
        : "text-[11px] text-dim underline decoration-dotted"}>
      <span aria-hidden>{open ? "▾" : "▸"}</span> {title}
      {hint && <span className="ml-auto text-[10px] normal-case text-dim">{hint}</span>}
    </button>
  );
  return panel ? (
    <div className="rounded-xl border border-line bg-ink-900/60" data-panel={storageKey ?? title} data-open={open}>
      {btn}
      {open && <div className="border-t border-line">{children}</div>}
    </div>
  ) : (
    <div data-collapsible={title} data-open={open}>
      {btn}
      {open && <div className="mt-1">{children}</div>}
    </div>
  );
}
