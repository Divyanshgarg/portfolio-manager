import { useMemo, useRef, useState } from "react";
import { Link, useMatch } from "react-router";
import { useHoldings } from "../api/queries";
import { DASH, formatPct, formatPrice, formatQty, signOf } from "../lib/money";
import { useOrigin } from "../lib/useOrigin";
import { matches, mergeByInstrument, type PanelRow, type PanelSort, readPanelSort, sortRows, writePanelSort } from "../lib/panel";
import { Badge } from "./Badge";
import { ResultsList, SearchInput, useSearch } from "./Search";

function RowBody({ r }: { r: PanelRow }) {
  const sign = r.day_change_pct === null ? 0 : signOf(r.day_change_pct);
  const tone = sign > 0 ? "text-gain" : sign < 0 ? "text-loss" : "text-muted";
  return (
    <span className="flex items-start justify-between gap-3 px-3 py-2">
      <span className="min-w-0">
        <span className="block truncate text-sm text-strong">{r.name}</span>
        <span className="block truncate text-xs text-muted">
          {r.holdings.map((h) => `${h.account_name} · ${formatQty(h.quantity)}`).join(", ")}
        </span>
      </span>
      <span className="shrink-0 text-right">
        <span className="block text-sm tabular-nums text-strong">{r.price === null ? DASH : formatPrice(r.price)}</span>
        <span className={`block text-xs tabular-nums ${tone}`}>
          {r.day_change_pct === null ? DASH : formatPct(r.day_change_pct, { signed: true })}
        </span>
        {(r.stale || r.price === null) && (
          <Badge tone="muted" title={r.price === null ? "No price" : "Price is stale"}>{r.price === null ? "no price" : "stale"}</Badge>
        )}
      </span>
    </span>
  );
}

/** Kite-style holdings list with search; one row per instrument, merged across accounts. */
export function HoldingsPanel({ className = "", autoFocusSearch = false }:
  { className?: string; autoFocusSearch?: boolean }) {
  const { data } = useHoldings();
  const [sort, setSort] = useState<PanelSort>(readPanelSort);
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const from = useOrigin();
  const openId = useMatch("/instruments/:id")?.params.id;

  const rows = useMemo(() => mergeByInstrument(data ?? []), [data]);
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sortRows(q ? rows.filter((r) => matches(q, r.name, r.instrument_id)) : rows, sort);
  }, [rows, query, sort]);
  const search = useSearch(query, shown, rows, setQuery, inputRef);
  const searching = query.trim() !== "";

  return (
    <aside aria-label="Holdings panel" className={`flex min-h-0 flex-col bg-surface ${className}`}>
      <div className="border-b border-line p-3">
        <SearchInput inputRef={inputRef} value={query} autoFocus={autoFocusSearch}
          onChange={(v) => { setQuery(v); search.resetActive(); }} onKeyDown={search.onKeyDown}
          listId={search.listId} expanded={searching && search.results.length > 0}
          activeId={search.results[search.current] ? search.optionId(search.results[search.current]) : undefined} />
      </div>
      <div className="flex items-center justify-between px-3 py-2 text-xs uppercase tracking-wide text-muted">
        <span>Holdings ({rows.length})</span>
        <select aria-label="Sort holdings" value={sort}
          onChange={(e) => { const v = e.target.value as PanelSort; setSort(v); writePanelSort(v); }}
          className="rounded-[3px] border border-line bg-surface px-1 py-0.5 text-xs normal-case text-fg focus-visible:outline-2 focus-visible:outline-accent">
          <option value="value">Value</option>
          <option value="day">Day change</option>
          <option value="name">Name</option>
        </select>
      </div>
      {searching ? (
        search.results.length > 0
          ? <ResultsList search={search} renderHeld={(r) => <RowBody r={r} />} />
          : <p className="px-3 py-4 text-sm text-muted">No matches</p>
      ) : (
        <ul className="min-h-0 flex-1 overflow-y-auto">
          {shown.map((r) => {
            const current = openId !== undefined && decodeURIComponent(openId) === r.instrument_id;
            return (
              <li key={r.instrument_id}>
                <Link to={`/instruments/${encodeURIComponent(r.instrument_id)}`} state={{ from }}
                  aria-current={current ? "page" : undefined}
                  className={`block border-b border-line hover:bg-surface-alt focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent ${current ? "bg-surface-alt shadow-[inset_2px_0_0_var(--color-accent)]" : ""}`}>
                  <RowBody r={r} />
                </Link>
              </li>
            );
          })}
          {shown.length === 0 && <li className="px-3 py-4 text-sm text-muted">No holdings yet</li>}
        </ul>
      )}
    </aside>
  );
}
