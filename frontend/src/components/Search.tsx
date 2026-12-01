import { type KeyboardEvent, useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useAccounts, useInstruments } from "../api/queries";
import type { PanelRow } from "../lib/panel";

export const SEARCH_INPUT_ID = "ledger-search";

interface Result { key: string; label: string; detail: string; to: string; group: "Instruments" | "Indices" | "Accounts" }

export const matches = (q: string, ...fields: (string | null | undefined)[]) =>
  fields.some((f) => f?.toLowerCase().includes(q));

/** Filters the panel (via `query`) and lists non-held instruments, indices and accounts. */
export function Search({ query, onQuery, rows, autoFocus }:
  { query: string; onQuery: (q: string) => void; rows: PanelRow[]; autoFocus?: boolean }) {
  const navigate = useNavigate();
  const listId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [active, setActive] = useState(0);
  const { data: instruments } = useInstruments();
  const { data: accounts } = useAccounts();

  useEffect(() => { if (autoFocus) inputRef.current?.focus(); }, [autoFocus]);

  const results = useMemo<Result[]>(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const held = new Set(rows.map((r) => r.instrument_id));
    const inst = (instruments ?? [])
      .filter((i) => !held.has(i.id) && matches(q, i.name, i.symbol, i.id))
      .map((i): Result => ({
        key: `i-${i.id}`, label: i.name, detail: i.symbol ?? i.id,
        to: `/instruments/${encodeURIComponent(i.id)}`,
        group: i.exchange === "INDEX" ? "Indices" : "Instruments",
      }));
    const accs = (accounts ?? []).filter((a) => matches(q, a.name, a.institution, a.id))
      .map((a): Result => ({ key: `a-${a.id}`, label: a.name, detail: a.institution, to: `/accounts/${encodeURIComponent(a.id)}`, group: "Accounts" }));
    // Keep each group contiguous so its heading is shown once.
    return [...inst.filter((r) => r.group === "Instruments"), ...inst.filter((r) => r.group === "Indices"), ...accs];
  }, [query, rows, instruments, accounts]);

  const current = Math.min(active, Math.max(results.length - 1, 0));

  const open = (r: Result) => { navigate(r.to); onQuery(""); inputRef.current?.blur(); };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (results.length === 0) return;
      e.preventDefault();
      setActive((current + (e.key === "ArrowDown" ? 1 : results.length - 1)) % results.length);
    } else if (e.key === "Enter") {
      if (results[current]) { e.preventDefault(); open(results[current]); }
    } else if (e.key === "Escape") {
      onQuery(""); inputRef.current?.blur();
    }
  };

  return (
    <div className="relative">
      <input
        ref={inputRef} id={SEARCH_INPUT_ID} type="text" role="combobox" aria-label="Search"
        aria-expanded={results.length > 0} aria-controls={listId} aria-autocomplete="list"
        aria-activedescendant={results[current] ? `${listId}-${results[current].key}` : undefined}
        placeholder="Search instruments, accounts  ⌘K" autoComplete="off" value={query}
        onChange={(e) => { onQuery(e.target.value); setActive(0); }} onKeyDown={onKeyDown}
        className="w-full rounded-[3px] border border-line bg-surface-alt px-3 py-2 text-sm text-fg placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
      />
      {results.length > 0 && (
        <ul id={listId} role="listbox" aria-label="Search results"
          className="mt-1 max-h-72 overflow-y-auto rounded-[3px] border border-line bg-surface text-sm">
          {results.map((r, i) => (
            <li key={r.key} role="presentation">
              {(i === 0 || results[i - 1].group !== r.group) && (
                <div className="border-t border-line px-3 pb-1 pt-2 text-[11px] uppercase tracking-wide text-muted first:border-t-0">{r.group}</div>
              )}
              <div id={`${listId}-${r.key}`} role="option" aria-selected={i === current}
                onMouseDown={(e) => e.preventDefault()} onClick={() => open(r)}
                className={`flex cursor-pointer items-baseline justify-between gap-2 px-3 py-1.5 ${i === current ? "bg-surface-alt text-strong" : "text-fg"}`}>
                <span className="truncate">{r.label}</span>
                <span className="shrink-0 text-xs text-muted">{r.detail}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
