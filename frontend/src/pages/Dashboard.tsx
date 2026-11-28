import { Link } from "react-router";
import { useSummary } from "../api/queries";
import { Badge } from "../components/Badge";
import { Card, Stat } from "../components/Card";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { DASH, formatINR, formatPct, signOf } from "../lib/money";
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
  // The API reports "0.00" for value and gain when nothing is priced; that is not a figure to show.
  const unpriced = s.positions > 0 && s.unpriced === s.positions;
  return (
    <>
      <PageHeader title="Dashboard" actions={<RefreshPrices />} />
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm text-slate-500">
        <span>{fresh.headline}</span>
        {fresh.warnings.map((w) => <Badge key={w} tone="warning">{w}</Badge>)}
      </div>
      {s.positions === 0 ? (
        <EmptyState title="No holdings yet">
          <Link to="/transactions" className="text-sky-700 underline dark:text-sky-400">Add a transaction</Link>
        </EmptyState>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Net worth" value={unpriced ? DASH : formatINR(s.market_value)} testId="net-worth" />
            <Stat label="Invested" value={formatINR(s.cost_basis)} testId="invested" />
            <Stat label="Unrealized gain" testId="unrealized-gain"
              value={unpriced ? DASH : formatINR(s.unrealized_gain, { signed: true })}
              tone={unpriced ? "neutral" : TONE[signOf(s.unrealized_gain)]}
              sub={unpriced ? undefined : formatPct(s.unrealized_gain_pct, { signed: true })} />
          </div>
          <ValueChart today={s.as_of} />
          {unpriced ? (
            <Card title="Allocation">
              <EmptyState title="No prices yet">Refresh prices to value your holdings.</EmptyState>
            </Card>
          ) : (
            <AllocationDonut classes={s.by_asset_class} />
          )}
        </div>
      )}
    </>
  );
}
