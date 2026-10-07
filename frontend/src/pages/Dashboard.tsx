import { Link } from "react-router";
import { useSummary } from "../api/queries";
import { Badge } from "../components/Badge";
import { Stat } from "../components/Card";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { formatINR, formatPct, signOf } from "../lib/money";
import { AllocationDonut } from "./dashboard/AllocationDonut";
import { freshnessParts } from "./dashboard/freshness";
import { RefreshPrices } from "./dashboard/RefreshPrices";
import { ValueChart } from "./dashboard/ValueChart";

const TONE = { 1: "gain", 0: "neutral", [-1]: "loss" } as const;

export default function Dashboard() {
  const summary = useSummary();

  if (summary.isPending) {
    return (<><PageHeader title="Dashboard" /><div className="grid gap-4 sm:grid-cols-3">
      <Skeleton /><Skeleton /><Skeleton /></div></>);
  }
  if (summary.isError) {
    return (<><PageHeader title="Dashboard" />
      <ErrorState error={summary.error} onRetry={() => summary.refetch()} /></>);
  }

  const s = summary.data;
  const fresh = freshnessParts(s);
  return (
    <>
      <PageHeader title="Dashboard" actions={<RefreshPrices />} />
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm text-slate-500">
        <span>{fresh.headline}</span>
        {fresh.warnings.map((w) => <Badge key={w} tone="warning">{w}</Badge>)}
      </div>
      {s.positions === 0 ? (
        <EmptyState title="No holdings yet">
          <Link to="/transactions" className="text-sky-700 underline">Add a transaction</Link>
        </EmptyState>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Net worth" value={formatINR(s.market_value)} testId="net-worth" />
            <Stat label="Invested" value={formatINR(s.cost_basis)} testId="invested" />
            <Stat label="Unrealized gain" testId="unrealized-gain"
              value={formatINR(s.unrealized_gain, { signed: true })}
              tone={TONE[signOf(s.unrealized_gain)]}
              sub={formatPct(s.unrealized_gain_pct, { signed: true })} />
          </div>
          <ValueChart today={s.as_of} />
          <AllocationDonut classes={s.by_asset_class} />
        </div>
      )}
    </>
  );
}
