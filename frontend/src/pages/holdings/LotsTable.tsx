import { useAccounts, useLots } from "../../api/queries";
import { Badge } from "../../components/Badge";
import { ErrorState, Skeleton } from "../../components/States";
import { formatDate } from "../../lib/dates";
import { formatINR, formatPrice, formatQty } from "../../lib/money";

/** `showAccount` adds an Account column, for views that span accounts. */
export function LotsTable({ instrumentId, accountId, showAccount = false }: {
  instrumentId: string; accountId?: string; showAccount?: boolean;
}) {
  const lots = useLots({ instrument_id: instrumentId, account_id: accountId });
  const accounts = useAccounts();
  const accountName = (id: string) => accounts.data?.find((a) => a.id === id)?.name ?? id;
  if (lots.isPending) return <Skeleton className="h-16" />;
  if (lots.isError) return <ErrorState error={lots.error} onRetry={() => lots.refetch()} />;
  if (lots.data.length === 0) return <p className="text-sm text-slate-500">No open lots.</p>;
  return (
    <table aria-label="Open lots" className="w-full text-sm">
      <thead className="text-left text-slate-500">
        <tr><th className="py-1">Acquired</th>{showAccount && <th>Account</th>}<th className="text-right">Quantity</th>
          <th className="text-right">Cost</th><th className="text-right">Cost / unit</th></tr>
      </thead>
      <tbody>
        {lots.data.map((lot) => (
          <tr key={lot.lot_id} className="border-t border-slate-100 dark:border-slate-800">
            <td className="py-1">{formatDate(lot.acquired_on)} {lot.is_bonus && <Badge tone="muted">bonus</Badge>}</td>
            {showAccount && <td>{accountName(lot.account_id)}</td>}
            <td className="text-right tabular-nums">{formatQty(lot.remaining_quantity)}</td>
            <td className="text-right tabular-nums">{formatINR(lot.remaining_cost)}</td>
            <td className="text-right tabular-nums">{formatPrice(lot.cost_per_unit)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
