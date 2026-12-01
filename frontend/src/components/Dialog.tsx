import { type ReactNode, useEffect, useId, useRef } from "react";

const FOCUSABLE =
  'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

/** A modal without <dialog>: jsdom does not implement showModal(). */
export function Dialog({ title, open, onClose, children, variant = "modal" }:
  { title: string; open: boolean; onClose: () => void; children: ReactNode; variant?: "modal" | "drawer" }) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);

  // Move focus in on open; hand it back to the opener however the dialog closes.
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const root = dialogRef.current;
    (root?.querySelector<HTMLElement>("[data-autofocus]") ?? root?.querySelector<HTMLElement>(FOCUSABLE))?.focus();
    return () => opener?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { onClose(); return; }
      if (e.key !== "Tab") return;
      const items = dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE);
      if (!items || items.length === 0) return;
      const first = items[0], last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || !dialogRef.current?.contains(active))) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && (active === last || !dialogRef.current?.contains(active))) {
        e.preventDefault(); first.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  const drawer = variant === "drawer";
  return (
    <div
      className={`fixed inset-0 z-50 flex bg-black/40 ${drawer ? "justify-start" : "items-end justify-center md:items-center"}`}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={titleId}
        className={drawer
          ? "flex h-full w-[300px] max-w-[85vw] animate-[drawer-in_150ms_ease-out] flex-col border-r border-line bg-surface text-fg shadow-xl"
          : "max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-t-[4px] border border-line bg-surface p-5 text-fg shadow-xl md:rounded-[4px]"}>
        <div className={`flex items-center justify-between ${drawer ? "border-b border-line px-3 py-1" : "mb-4"}`}>
          <h2 id={titleId} className="text-lg font-normal text-strong">{title}</h2>
          <button type="button" aria-label="Close" onClick={onClose}
            className="-m-2 flex min-h-11 min-w-11 items-center justify-center rounded-[3px] text-muted hover:bg-surface-alt">✕</button>
        </div>
        {drawer ? <div className="min-h-0 flex-1">{children}</div> : children}
      </div>
    </div>
  );
}
