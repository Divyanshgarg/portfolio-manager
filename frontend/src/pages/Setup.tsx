import { useState } from "react";
import { Link } from "react-router";
import { useAccounts, useInstruments } from "../api/queries";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { useOrigin } from "../lib/useOrigin";
import { DASH } from "../lib/money";
import { assetClassLabel } from "../lib/labels";
import { AddAccountDialog } from "./setup/AddAccountDialog";
import { AddInstrumentDialog } from "./setup/AddInstrumentDialog";

const TABLE_WRAP = "overflow-x-auto";
const HEAD = "text-left text-[11px] uppercase tracking-wide text-muted";
const LIST = "divide-y divide-line text-sm md:hidden";
const ROW = "border-t border-line";

function Accounts() {
  const accounts = useAccounts();
  const [adding, setAdding] = useState(false);
  return (
    <Card title="Accounts">
      <div className="mb-3">
        <Button variant="primary" onClick={() => setAdding(true)}>Add account</Button>
      </div>
      {accounts.isPending && <Skeleton className="h-24" />}
      {accounts.isError && <ErrorState error={accounts.error} onRetry={() => accounts.refetch()} />}
      {accounts.data && accounts.data.length === 0 && <EmptyState title="No accounts yet" />}
      {accounts.data && accounts.data.length > 0 && (
        <>
        <div className={`${TABLE_WRAP} hidden md:block`}>
          <table aria-label="Accounts" className="w-full text-sm">
            <thead className={HEAD}>
              <tr><th className="py-2 pr-3">Name</th><th className="pr-3">Institution</th><th className="pr-3">Type</th><th>Status</th></tr>
            </thead>
            <tbody>
              {accounts.data.map((a) => (
                <tr key={a.id} className={ROW}>
                  <td className="py-2 pr-3">{a.name}</td>
                  <td className="pr-3">{a.institution}</td>
                  <td className="pr-3">{a.account_type}</td>
                  <td>{a.is_active ? "Active" : "Closed"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ul aria-label="Accounts (phone)" className={LIST}>
          {accounts.data.map((a) => (
            <li key={a.id} className="py-3">
              <div className="font-medium">{a.name}</div>
              <div className="text-muted">{a.institution} · {a.account_type} · {a.is_active ? "Active" : "Closed"}</div>
            </li>
          ))}
        </ul>
        </>
      )}
      <AddAccountDialog open={adding} onClose={() => setAdding(false)} />
    </Card>
  );
}

function Instruments() {
  const from = useOrigin();
  const instruments = useInstruments();
  const [adding, setAdding] = useState(false);
  return (
    <Card title="Instruments">
      <div className="mb-3">
        <Button variant="primary" onClick={() => setAdding(true)}>Add instrument</Button>
      </div>
      {instruments.isPending && <Skeleton className="h-24" />}
      {instruments.isError && <ErrorState error={instruments.error} onRetry={() => instruments.refetch()} />}
      {instruments.data && instruments.data.length === 0 && <EmptyState title="No instruments yet" />}
      {instruments.data && instruments.data.length > 0 && (
        <>
        <div className={`${TABLE_WRAP} hidden md:block`}>
          <table aria-label="Instruments" className="w-full text-sm">
            <thead className={HEAD}>
              <tr>
                <th className="py-2 pr-3">Name</th><th className="pr-3">Asset class</th><th className="pr-3">Symbol</th>
                <th className="pr-3">ISIN</th><th className="pr-3">Exchange</th><th>AMFI code</th>
              </tr>
            </thead>
            <tbody>
              {instruments.data.map((i) => (
                <tr key={i.id} className={ROW}>
                  <td className="py-2 pr-3">
                    <Link to={`/instruments/${i.id}`} state={{ from }} className="text-strong hover:text-accent hover:underline">{i.name}</Link>
                  </td>
                  <td className="pr-3">{assetClassLabel(i.asset_class)}</td>
                  <td className="pr-3">{i.symbol || DASH}</td>
                  <td className="pr-3">{i.isin || DASH}</td>
                  <td className="pr-3">{i.exchange || DASH}</td>
                  <td>{i.amfi_scheme_code || DASH}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ul aria-label="Instruments (phone)" className={LIST}>
          {instruments.data.map((i) => (
            <li key={i.id} className="py-3">
              <Link to={`/instruments/${i.id}`} state={{ from }} className="font-medium text-strong hover:text-accent hover:underline">{i.name}</Link>
              <div className="text-muted">
                {[assetClassLabel(i.asset_class), i.symbol, i.isin, i.exchange, i.amfi_scheme_code && `AMFI ${i.amfi_scheme_code}`]
                  .filter(Boolean).join(" · ")}
              </div>
            </li>
          ))}
        </ul>
        </>
      )}
      <AddInstrumentDialog open={adding} onClose={() => setAdding(false)} />
    </Card>
  );
}

export default function Setup() {
  return (
    <>
      <PageHeader title="Accounts & instruments" />
      <div className="space-y-4">
        <Accounts />
        <Instruments />
      </div>
    </>
  );
}
