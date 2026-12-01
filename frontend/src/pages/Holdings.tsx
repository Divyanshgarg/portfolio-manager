import { Link } from "react-router";
import { useHoldings, useSummary } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { groupHoldings } from "./holdings/group";
import { HoldingsGroup } from "./holdings/HoldingsGroup";

export default function Holdings() {
  const holdings = useHoldings();
  const summary = useSummary();

  if (holdings.isError || summary.isError) {
    return <><PageHeader title="Holdings" /><ErrorState error={holdings.error ?? summary.error} onRetry={() => { holdings.refetch(); summary.refetch(); }} /></>;
  }
  if (holdings.isPending || summary.isPending) return <><PageHeader title="Holdings" /><Skeleton className="h-64" /></>;
  if (holdings.data.length === 0) {
    return (<><PageHeader title="Holdings" /><EmptyState title="No holdings yet">
      <Link to="/transactions" className="text-accent underline">Add a transaction</Link></EmptyState></>);
  }
  return (
    <>
      <PageHeader title="Holdings" />
      <div className="space-y-4">
        {groupHoldings(holdings.data, summary.data.by_asset_class).map((g) => <HoldingsGroup key={g.assetClass} group={g} />)}
      </div>
    </>
  );
}
