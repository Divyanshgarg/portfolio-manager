import { useState } from "react";
import { Link } from "react-router";
import type { Transaction } from "../api/client";
import { useAccounts, useInstruments, useTransactions } from "../api/queries";
import { Badge } from "../components/Badge";
import { SelectField, TextField } from "../components/Field";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { formatDate } from "../lib/dates";
import { TXN_TYPES } from "../lib/enums";
import { txnTypeLabel } from "../lib/labels";
import { DASH, formatINR } from "../lib/money";
import { txnDetails } from "../lib/txn";
import { NewTransactionDialog } from "./transactions/NewTransactionDialog";
import { ReverseDialog } from "./transactions/ReverseDialog";

const ALL = { value: "", label: "All" };
const TYPE_FILTER = [ALL, ...TXN_TYPES.map((t) => ({ value: t, label: txnTypeLabel(t) }))];

function RowAction({ txn, onReverse }: { txn: Transaction; onReverse: (t: Transaction) => void }) {
  if (txn.reversed_by) return <Badge tone="muted">reversed</Badge>;
  if (txn.reverses_txn_id) return <Badge tone="muted">reversal</Badge>;
  return (
    <button type="button" onClick={() => onReverse(txn)}
      className="min-h-11 rounded border border-slate-300 px-3 py-0.5 text-xs md:min-h-0 md:px-2 dark:border-slate-700">Reverse</button>
  );
}

export default function Transactions() {
  const accounts = useAccounts();
  const instruments = useInstruments();
  const [accountId, setAccountId] = useState("");
  const [instrumentId, setInstrumentId] = useState("");
  const [txnType, setTxnType] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [adding, setAdding] = useState(false);
  const [reversing, setReversing] = useState<Transaction | null>(null);

  const txns = useTransactions({
    account_id: accountId, instrument_id: instrumentId, txn_type: txnType, from, to,
  });

  const accountName = (id: string) => accounts.data?.find((a) => a.id === id)?.name ?? id;
  const instrumentName = (id: string | null) =>
    id === null ? DASH : instruments.data?.find((i) => i.id === id)?.name ?? id;

  return (
    <>
      <PageHeader title="Transactions" actions={
        <>
          <Link to="/import"
            className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium dark:border-slate-700">Import</Link>
          <button type="button" onClick={() => setAdding(true)}
            className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white">New transaction</button>
        </>
      } />

      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-5">
        <SelectField label="Filter by account" value={accountId} onChange={(e) => setAccountId(e.target.value)}
          options={[ALL, ...(accounts.data ?? []).map((a) => ({ value: a.id, label: a.name }))]} />
        <SelectField label="Filter by instrument" value={instrumentId} onChange={(e) => setInstrumentId(e.target.value)}
          options={[ALL, ...(instruments.data ?? []).map((i) => ({ value: i.id, label: i.name }))]} />
        <SelectField label="Filter by type" value={txnType} onChange={(e) => setTxnType(e.target.value)}
          options={TYPE_FILTER} />
        <TextField label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        <TextField label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
      </div>

      {txns.isPending && <Skeleton className="h-40" />}
      {txns.isError && <ErrorState error={txns.error} onRetry={() => txns.refetch()} />}
      {txns.data && txns.data.length === 0 && <EmptyState title="No transactions match these filters" />}
      {txns.data && txns.data.length > 0 && (
        <>
          <div className="hidden overflow-x-auto rounded-xl border border-slate-200 bg-white md:block dark:border-slate-800 dark:bg-slate-900">
            <table aria-label="Ledger" className="w-full text-sm">
              <thead className="text-left text-slate-500">
                <tr>
                  <th className="px-3 py-2">Date</th><th className="pr-3">Type</th><th className="pr-3">Account</th>
                  <th className="pr-3">Instrument</th><th className="pr-3">Details</th><th className="text-right">Amount</th><th className="px-3" />
                </tr>
              </thead>
              <tbody>
                {txns.data.map((t) => (
                  <tr key={t.id} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="px-3 py-2">{formatDate(t.trade_date)}</td>
                    <td className="pr-3">{txnTypeLabel(t.txn_type)}</td>
                    <td className="pr-3">{accountName(t.account_id)}</td>
                    <td className="pr-3">{instrumentName(t.instrument_id)}</td>
                    <td className="pr-3 tabular-nums">{txnDetails(t)}</td>
                    <td className="text-right tabular-nums">{formatINR(t.net_amount)}</td>
                    <td className="px-3 text-right"><RowAction txn={t} onReverse={setReversing} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <ul aria-label="Ledger (phone)" className="space-y-2 md:hidden">
            {txns.data.map((t) => (
              <li key={t.id} className="rounded-xl border border-slate-200 bg-white p-3 text-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="font-medium">{txnTypeLabel(t.txn_type)} · {instrumentName(t.instrument_id)}</span>
                  <span className="tabular-nums">{formatINR(t.net_amount)}</span>
                </div>
                <div className="mt-1 flex items-baseline justify-between gap-2 text-slate-500 dark:text-slate-400">
                  <span>{formatDate(t.trade_date)} · {accountName(t.account_id)}</span>
                  <span className="tabular-nums">{txnDetails(t)}</span>
                </div>
                <div className="mt-2"><RowAction txn={t} onReverse={setReversing} /></div>
              </li>
            ))}
          </ul>
        </>
      )}

      <NewTransactionDialog open={adding} onClose={() => setAdding(false)} />
      <ReverseDialog txn={reversing} instrumentName={reversing ? instrumentName(reversing.instrument_id) : ""}
        onClose={() => setReversing(null)} />
    </>
  );
}
