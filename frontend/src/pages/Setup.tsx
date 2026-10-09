import { useState } from "react";
import { Link } from "react-router";
import { useAccounts, useInstruments } from "../api/queries";
import { Card } from "../components/Card";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { DASH } from "../lib/money";
import { assetClassLabel } from "../lib/labels";
import { AddAccountDialog } from "./setup/AddAccountDialog";
import { AddInstrumentDialog } from "./setup/AddInstrumentDialog";

const ADD_BUTTON = "rounded-lg bg-sky-600 px-3 py-1.5 text-sm font-medium text-white";
const TABLE_WRAP = "overflow-x-auto";
const HEAD = "text-left text-slate-500";
const ROW = "border-t border-slate-100 dark:border-slate-800";

function Accounts() {
  const accounts = useAccounts();
  const [adding, setAdding] = useState(false);
  return (
    <Card title="Accounts">
      <div className="mb-3">
        <button type="button" onClick={() => setAdding(true)} className={ADD_BUTTON}>Add account</button>
      </div>
      {accounts.isPending && <Skeleton className="h-24" />}
      {accounts.isError && <ErrorState error={accounts.error} onRetry={() => accounts.refetch()} />}
      {accounts.data && accounts.data.length === 0 && <EmptyState title="No accounts yet" />}
      {accounts.data && accounts.data.length > 0 && (
        <div className={TABLE_WRAP}>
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
      )}
      <AddAccountDialog open={adding} onClose={() => setAdding(false)} />
    </Card>
  );
}

function Instruments() {
  const instruments = useInstruments();
  const [adding, setAdding] = useState(false);
  return (
    <Card title="Instruments">
      <div className="mb-3">
        <button type="button" onClick={() => setAdding(true)} className={ADD_BUTTON}>Add instrument</button>
      </div>
      {instruments.isPending && <Skeleton className="h-24" />}
      {instruments.isError && <ErrorState error={instruments.error} onRetry={() => instruments.refetch()} />}
      {instruments.data && instruments.data.length === 0 && <EmptyState title="No instruments yet" />}
      {instruments.data && instruments.data.length > 0 && (
        <div className={TABLE_WRAP}>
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
                    <Link to={`/instruments/${i.id}`} className="text-sky-700 hover:underline dark:text-sky-400">{i.name}</Link>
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
