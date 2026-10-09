import { type FormEvent, useState } from "react";
import type { Transaction } from "../../api/client";
import { useReverseTransaction } from "../../api/queries";
import { Dialog } from "../../components/Dialog";
import { TextField } from "../../components/Field";
import { errorMessage } from "../../components/States";
import { formatDate } from "../../lib/dates";
import { txnTypeLabel } from "../../lib/labels";

function ReverseForm({ txn, instrumentName, onClose }:
  { txn: Transaction; instrumentName: string; onClose: () => void }) {
  const reverse = useReverseTransaction();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!reason.trim()) { setError("Required"); return; }
    setError(undefined);
    reverse.mutate({ id: txn.id, reason: reason.trim() }, { onSuccess: onClose });
  }

  return (
    <form noValidate onSubmit={submit} className="space-y-3">
      <p className="text-sm text-slate-500 dark:text-slate-400">
        {formatDate(txn.trade_date)} · {txnTypeLabel(txn.txn_type)} · {instrumentName}
      </p>
      <TextField label="Reason" value={reason} error={error} onChange={(e) => setReason(e.target.value)} />
      {reverse.isError && (
        <p role="alert" className="whitespace-pre-line text-sm text-rose-700 dark:text-rose-400">{errorMessage(reverse.error)}</p>
      )}
      <div className="flex justify-end gap-2 pt-1">
        <button type="button" onClick={onClose}
          className="rounded-lg border border-slate-300 px-4 py-2 text-sm dark:border-slate-700">Cancel</button>
        <button type="submit" disabled={reverse.isPending}
          className="rounded-lg bg-rose-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
          Confirm reversal
        </button>
      </div>
    </form>
  );
}

export function ReverseDialog({ txn, instrumentName, onClose }:
  { txn: Transaction | null; instrumentName: string; onClose: () => void }) {
  return (
    <Dialog title="Reverse transaction" open={txn !== null} onClose={onClose}>
      {txn && <ReverseForm key={txn.id} txn={txn} instrumentName={instrumentName} onClose={onClose} />}
    </Dialog>
  );
}
