import { Link } from "react-router";
import type { AccountSummary } from "../api/client";
import { useAccountSummaries } from "../api/queries";
import { Badge } from "../components/Badge";
import { Change } from "../components/Change";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { DASH, formatINR } from "../lib/money";
import { useOrigin } from "../lib/useOrigin";
import { Pct } from "./holdings/HoldingsGroup";

const COLUMNS = [
  { label: "Account", numeric: false }, { label: "Institution", numeric: false },
  { label: "Type", numeric: false }, { label: "Holdings", numeric: true },
  { label: "Current value", numeric: true }, { label: "Invested", numeric: true },
  { label: "P&L", numeric: true }, { label: "Day %", numeric: true },
];

const LINK = "font-medium hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-accent";

/** Held value, or a dash for an account with nothing in it or nothing priced. */
const value = (a: AccountSummary, v: string | null) =>
  (a.holdings === 0 || a.unpriced === a.holdings || v == null ? DASH : formatINR(v));

export default function Accounts() {
  const accounts = useAccountSummaries();
  const from = useOrigin();

  if (accounts.isPending) return <><PageHeader title="Accounts" /><Skeleton className="h-40" /></>;
  if (accounts.isError) {
    return <><PageHeader title="Accounts" /><ErrorState error={accounts.error} onRetry={() => accounts.refetch()} /></>;
  }
  if (accounts.data.length === 0) {
    return <><PageHeader title="Accounts" /><EmptyState title="No accounts yet">
      <Link to="/setup" className="text-accent underline">Add an account</Link></EmptyState></>;
  }

  // The server already orders these: active first, then by value, then name.
  return (
    <>
      <PageHeader title="Accounts" />
      <div className="hidden overflow-x-auto rounded-[4px] border border-line bg-surface md:block">
        <table aria-label="Accounts" className="w-full text-sm">
          <thead>
            <tr className="text-left text-[11px] uppercase tracking-wide text-muted">
              {COLUMNS.map((c) => (
                <th key={c.label} className={`px-3 py-2 font-medium ${c.numeric ? "text-right" : ""}`}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {accounts.data.map((a) => (
              <tr key={a.account_id} className={`border-t border-line hover:bg-surface-alt ${a.is_active ? "" : "text-muted"}`}>
                <td className="px-3 py-2">
                  <Link to={`/accounts/${a.account_id}`} state={{ from }} className={`${LINK} ${a.is_active ? "text-strong" : "text-muted"}`}>{a.name}</Link>
                  {!a.is_active && <> <Badge tone="muted">Inactive</Badge></>}
                </td>
                <td className="px-3">{a.institution}</td>
                <td className="px-3">{a.account_type}</td>
                <td className="px-3 text-right tabular-nums">{a.holdings}</td>
                <td className={`px-3 text-right tabular-nums ${a.is_active ? "text-strong" : ""}`}>{value(a, a.market_value)}</td>
                <td className="px-3 text-right tabular-nums">{value(a, a.cost_basis)}</td>
                <td className="whitespace-nowrap px-3 text-right">
                  {a.holdings === 0 || a.unpriced === a.holdings ? DASH : <Change value={a.unrealized_gain} pct={a.unrealized_gain_pct} />}
                </td>
                <td className="px-3 text-right">{a.holdings === 0 ? DASH : <Pct value={a.day_change_pct} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul aria-label="Accounts (phone)" className="divide-y divide-line rounded-[4px] border border-line bg-surface md:hidden">
        {accounts.data.map((a) => (
          <li key={a.account_id} className={`px-4 py-3 ${a.is_active ? "" : "text-muted"}`}>
            <div className="flex items-baseline justify-between gap-2">
              <span>
                <Link to={`/accounts/${a.account_id}`} state={{ from }} className={`${LINK} ${a.is_active ? "text-strong" : "text-muted"}`}>{a.name}</Link>
                {!a.is_active && <> <Badge tone="muted">Inactive</Badge></>}
              </span>
              <span className="tabular-nums">{value(a, a.market_value)}</span>
            </div>
            <div className="mt-1 flex justify-between text-sm text-muted">
              <span>{a.institution} · {a.account_type} · {a.holdings} holdings</span>
              {a.holdings > 0 && <Change value={a.unrealized_gain} pct={a.unrealized_gain_pct} />}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
