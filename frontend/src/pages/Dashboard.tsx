import { Link } from "react-router";
import { useSummary } from "../api/queries";
import { Badge } from "../components/Badge";
import { Card } from "../components/Card";
import { Change } from "../components/Change";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { DASH, formatINR } from "../lib/money";
import { AccountsList } from "./dashboard/AccountsList";
import { AllocationBar } from "./dashboard/AllocationBar";
import { freshnessParts } from "./dashboard/freshness";
import { BigFigure, Figure } from "./dashboard/Figures";
import { RefreshPrices } from "./dashboard/RefreshPrices";
import { ValueChart } from "./dashboard/ValueChart";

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
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm text-muted">
        <span>{fresh.headline}</span>
        {fresh.warnings.map((w) => <Badge key={w} tone="warning">{w}</Badge>)}
      </div>
      {s.positions === 0 ? (
        <EmptyState title="No holdings yet">
          <Link to="/transactions" className="text-accent underline">Add a transaction</Link>
        </EmptyState>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="space-y-4">
              <BigFigure label="Current value" testId="net-worth" value={unpriced ? DASH : formatINR(s.market_value)} />
              <div className="grid gap-4 sm:grid-cols-3">
                <Figure label="Invested"><span data-testid="invested">{formatINR(s.cost_basis)}</span></Figure>
                <Figure label="Total P&L">
                  <span data-testid="unrealized-gain">
                    {unpriced ? DASH : <Change value={s.unrealized_gain} pct={s.unrealized_gain_pct} />}
                  </span>
                </Figure>
                <Figure label="Day's change" hint="Since each holding's previous close">
                  <span data-testid="day-change"><Change value={s.day_change} pct={s.day_change_pct} /></span>
                </Figure>
              </div>
            </div>
            <div className="space-y-4">
              {unpriced ? (
                <Card title="Allocation">
                  <EmptyState title="No prices yet">Refresh prices to value your holdings.</EmptyState>
                </Card>
              ) : (
                <>
                  <AllocationBar classes={s.by_asset_class} />
                  <AccountsList />
                </>
              )}
            </div>
          </div>
          <ValueChart today={s.as_of} />
        </div>
      )}
    </>
  );
}
