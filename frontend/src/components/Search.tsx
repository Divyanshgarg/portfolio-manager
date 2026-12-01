import { type KeyboardEvent, type RefObject, useEffect, useId, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useAccounts, useInstruments } from "../api/queries";
import { originFor } from "../lib/origin";
import { matches, type PanelRow } from "../lib/panel";

export const SEARCH_INPUT_ID = "ledger-search";

export type ResultGroup = "Holdings" | "Instruments" | "Indices" | "Accounts";
const GROUP_ORDER: ResultGroup[] = ["Holdings", "Instruments", "Indices", "Accounts"];

export interface Result {
  key: string; group: ResultGroup; to: string; label: string; detail: string;
  /** Set for held instruments, which render as full panel rows. */
  row?: PanelRow;
}

/**
 * Search state for the panel: held matches first (`shown`, already filtered), then
 * non-held instruments, indices and accounts. ↑/↓/Enter/Esc act on the flat result list.
 */
export function useSearch(query: string, shown: PanelRow[], held: PanelRow[], onQuery: (q: string) => void,
                          inputRef: RefObject<HTMLInputElement | null>) {
  const navigate = useNavigate();
  const here = useLocation().pathname;
  const listId = useId();
  const [active, setActive] = useState(0);
  const { data: instruments } = useInstruments();
  const { data: accounts } = useAccounts();

  const results = useMemo<Result[]>(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const heldIds = new Set(held.map((r) => r.instrument_id));
    const link = (kind: "instruments" | "accounts", id: string) => `/${kind}/${encodeURIComponent(id)}`;
    const out: Result[] = [
      ...shown.map((r): Result => ({
        key: `h-${r.instrument_id}`, group: "Holdings", to: link("instruments", r.instrument_id),
        label: r.name, detail: r.instrument_id, row: r,
      })),
      ...(instruments ?? [])
        .filter((i) => !heldIds.has(i.id) && matches(q, i.name, i.symbol, i.id))
        .map((i): Result => ({
          key: `i-${i.id}`, group: i.exchange === "INDEX" ? "Indices" : "Instruments",
          to: link("instruments", i.id), label: i.name, detail: i.symbol ?? i.id,
        })),
      ...(accounts ?? []).filter((a) => matches(q, a.name, a.institution, a.id))
        .map((a): Result => ({ key: `a-${a.id}`, group: "Accounts", to: link("accounts", a.id), label: a.name, detail: a.institution })),
    ];
    return GROUP_ORDER.flatMap((g) => out.filter((r) => r.group === g));
  }, [query, shown, held, instruments, accounts]);

  const current = Math.min(active, Math.max(results.length - 1, 0));
  const optionId = (r: Result) => `${listId}-${r.key}`;

  useEffect(() => {
    if (results[current]) document.getElementById(optionId(results[current]))?.scrollIntoView?.({ block: "nearest" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current, results]);

  const open = (r: Result) => {
    // Instrument pages offer a way back to where the search was made.
    navigate(r.to, r.to.startsWith("/instruments/") ? { state: { from: originFor(here, accounts) } } : undefined);
    onQuery("");
    inputRef.current?.blur();
  };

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

  return { results, current, listId, optionId, open, onKeyDown, resetActive: () => setActive(0) };
}

export function SearchInput({ inputRef, value, onChange, onKeyDown, listId, expanded, activeId, autoFocus }: {
  inputRef: RefObject<HTMLInputElement | null>; value: string; onChange: (v: string) => void;
  onKeyDown: (e: KeyboardEvent<HTMLInputElement>) => void; listId: string;
  expanded: boolean; activeId?: string; autoFocus?: boolean;
}) {
  return (
    <input
      ref={inputRef} id={SEARCH_INPUT_ID} type="text" role="combobox" aria-label="Search"
      aria-expanded={expanded} aria-controls={expanded ? listId : undefined} aria-autocomplete="list"
      aria-activedescendant={activeId} data-autofocus={autoFocus ? "" : undefined}
      placeholder="Search instruments, accounts  ⌘K" autoComplete="off" value={value}
      onChange={(e) => onChange(e.target.value)} onKeyDown={onKeyDown}
      className="w-full rounded-[3px] border border-line bg-surface-alt px-3 py-2 text-sm text-fg placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
    />
  );
}

/** The listbox: one labelled group per result kind, a divider between groups. */
export function ResultsList({ search, renderHeld }:
  { search: ReturnType<typeof useSearch>; renderHeld: (r: PanelRow) => React.ReactNode }) {
  const { results, current, listId, optionId, open } = search;
  const groups = GROUP_ORDER.map((g) => ({ g, items: results.filter((r) => r.group === g) })).filter((x) => x.items.length > 0);
  return (
    <ul id={listId} role="listbox" aria-label="Search results" className="min-h-0 flex-1 overflow-y-auto text-sm">
      {groups.map(({ g, items }, gi) => (
        <li key={g} role="presentation" className={gi > 0 ? "border-t-2 border-line" : ""}>
          <div role="group" aria-labelledby={`${listId}-${g}`}>
            <div id={`${listId}-${g}`} className="px-3 pb-1 pt-2 text-[11px] uppercase tracking-wide text-muted">{g}</div>
            {items.map((r) => (
              <div key={r.key} id={optionId(r)} role="option" aria-selected={results[current] === r}
                onMouseDown={(e) => e.preventDefault()} onClick={() => open(r)}
                className={`cursor-pointer ${results[current] === r ? "bg-surface-alt" : ""}`}>
                {r.row ? renderHeld(r.row) : (
                  <div className="flex items-baseline justify-between gap-2 px-3 py-1.5 text-strong">
                    <span className="truncate">{r.label}</span>
                    <span className="shrink-0 text-xs text-muted">{r.detail}</span>
                  </div>
                )}
              </div>
            ))}
          </div>
        </li>
      ))}
    </ul>
  );
}
