import { Link, useLocation, useParams } from "react-router";
import { useAccountSummaries, useHoldings } from "../api/queries";
import { Badge } from "../components/Badge";
import { Card, Stat } from "../components/Card";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import type { Origin } from "../lib/origin";
import { DASH, formatINR, signOf } from "../lib/money";
import { HoldingsGroup, Pct } from "./holdings/HoldingsGroup";
import { TransactionsTable } from "./Transactions";

const ACCOUNTS: Origin = { to: "/accounts", label: "Accounts" };
const TONE = { 1: "gain", 0: "neutral", [-1]: "loss" } as const;

export default function Account() {
  const id = useParams<{ id: string }>().id!;
  const from = (useLocation().state as { from?: Origin } | null)?.from ?? ACCOUNTS;
  const summaries = useAccountSummaries();
  const holdings = useHoldings();

  if (summaries.isPending) return <><PageHeader title="Account" back={from} /><Skeleton className="h-40" /></>;
  if (summaries.isError) {
    return <><PageHeader title="Account" back={from} />
      <ErrorState error={summaries.error} onRetry={() => summaries.refetch()} /></>;
  }
  const account = summaries.data.find((a) => a.account_id === id);
  if (!account) {
    return (
      <>
        <PageHeader title="Account not found" back={from}
          crumbs={[from]} />
        <Link to="/accounts" className="text-accent underline">Back to Accounts</Link>
      </>
    );
  }

  const rows = (holdings.data ?? []).filter((h) => h.account_id === id);
  // Nothing held, or nothing held that has a price: no figure beats a misleading zero.
  const empty = account.unpriced === account.holdings;
  return (
    <>
      <PageHeader title={account.name} back={from}
        crumbs={[from, { label: account.name }]} />
      <p className="-mt-2 mb-4 flex flex-wrap items-center gap-2 text-sm text-muted">
        <span>{account.institution} · {account.account_type}</span>
        {!account.is_active && <Badge tone="muted">Inactive</Badge>}
      </p>

      <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Current value" value={empty ? DASH : formatINR(account.market_value)} />
        <Stat label="Invested" value={empty ? DASH : formatINR(account.cost_basis)} />
        <Stat label="P&L" value={empty ? DASH : formatINR(account.unrealized_gain, { signed: true })}
          tone={empty ? "neutral" : TONE[signOf(account.unrealized_gain)]}
          sub={empty ? undefined : <Pct value={account.unrealized_gain_pct} />} />
        <Stat label="Day's change" value={empty || account.day_change == null ? DASH : formatINR(account.day_change, { signed: true })}
          tone={empty || account.day_change == null ? "neutral" : TONE[signOf(account.day_change)]}
          sub={empty ? undefined : <Pct value={account.day_change_pct} />} />
      </div>

      <div className="space-y-4">
        {holdings.isError && <ErrorState error={holdings.error} onRetry={() => holdings.refetch()} />}
        {holdings.isPending && <Skeleton className="h-32" />}
        {holdings.data && (rows.length === 0
          ? <EmptyState title="No holdings in this account" />
          : <HoldingsGroup hideAccount from={{ to: `/accounts/${id}`, label: account.name }} group={{ assetClass: id, label: account.name, marketValue: account.market_value, weightPct: null, rows }} />)}
        <Card title="Transactions"><TransactionsTable filters={{ account_id: id }} /></Card>
      </div>
    </>
  );
}
