import { Link, useLocation } from "react-router";
import { useAccounts, useTicker } from "../api/queries";
import { originFor } from "../lib/origin";
import { DASH, formatPct, formatPrice, signOf } from "../lib/money";

/** The tracked indices' latest close and day change, in the top bar. Hidden below lg. */
export function Ticker() {
  const { data } = useTicker();
  const accounts = useAccounts().data;
  const here = useLocation().pathname;
  if (!data || data.length === 0) return null;
  return (
    <ul aria-label="Market" className="hidden min-w-0 items-center gap-5 overflow-hidden text-xs lg:flex">
      {data.map((t) => {
        const sign = t.change_pct === null ? 0 : signOf(t.change_pct);
        const tone = sign > 0 ? "text-gain" : sign < 0 ? "text-loss" : "text-muted";
        return (
          <li key={t.instrument_id} className="shrink-0">
            <Link to={`/instruments/${encodeURIComponent(t.instrument_id)}`} state={{ from: originFor(here, accounts) }}
              className="flex items-baseline gap-2 rounded-sm hover:text-strong focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent">
              <span className="text-muted">{t.name}</span>
              <span className="tabular-nums text-strong">{t.close === null ? DASH : formatPrice(t.close)}</span>
              <span className={`tabular-nums ${tone}`}>
                {t.change_pct === null ? DASH : formatPct(t.change_pct, { signed: true })}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
