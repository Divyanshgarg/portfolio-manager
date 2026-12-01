import { Link } from "react-router";
import { useAccountSummaries } from "../../api/queries";
import { Card } from "../../components/Card";
import { Change } from "../../components/Change";
import { DASH, formatINR } from "../../lib/money";
import { useOrigin } from "../../lib/useOrigin";

/** Accounts that hold something, each linking to its page. Hidden while loading or on error: the page stands without it. */
export function AccountsList() {
  const accounts = useAccountSummaries();
  const from = useOrigin();
  const held = (accounts.data ?? []).filter((a) => a.holdings > 0);
  if (held.length === 0) return null;
  return (
    <Card title="Accounts">
      <ul aria-label="Accounts" className="divide-y divide-line text-sm">
        {held.map((a) => (
          <li key={a.account_id}>
            <Link to={`/accounts/${a.account_id}`} state={{ from }}
              className="flex items-center gap-3 py-2 hover:bg-surface-alt focus-visible:outline-2 focus-visible:outline-accent">
              <span className="flex-1 text-fg">{a.name}</span>
              <span className="tabular-nums text-strong">{a.unpriced === a.holdings ? DASH : formatINR(a.market_value)}</span>
              <span className="w-28 text-right"><Change value={a.day_change} pct={a.day_change_pct} /></span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}
