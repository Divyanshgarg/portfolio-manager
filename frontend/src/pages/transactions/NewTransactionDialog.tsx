import { type FormEvent, useState } from "react";
import { useAccounts, useCreateTransaction, useInstruments } from "../../api/queries";
import { Dialog } from "../../components/Dialog";
import { SelectField, TextField } from "../../components/Field";
import { errorMessage } from "../../components/States";
import { txnTypeLabel } from "../../lib/labels";
import {
  buildPayload, EMPTY_FORM, FIELD_LABELS, FORM_TYPES, type FormType, type FormValues, fieldsFor, validate,
} from "./form";

const TYPE_OPTIONS = FORM_TYPES.map((t) => ({ value: t, label: txnTypeLabel(t) }));
const CHOOSE = { value: "", label: "Choose…" };

function NewTransactionForm({ onClose }: { onClose: () => void }) {
  const accounts = useAccounts();
  const instruments = useInstruments();
  const create = useCreateTransaction();
  const [values, setValues] = useState<FormValues>(EMPTY_FORM);
  const [errors, setErrors] = useState<Partial<Record<keyof FormValues, string>>>({});

  const set = <K extends keyof FormValues>(key: K, value: FormValues[K]) =>
    setValues((v) => ({ ...v, [key]: value }));

  function submit(e: FormEvent) {
    e.preventDefault();
    const found = validate(values);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    create.mutate(buildPayload(values), { onSuccess: onClose });
  }

  return (
    <form noValidate onSubmit={submit} className="space-y-3">
      <SelectField label="Type" value={values.txn_type} options={TYPE_OPTIONS}
        onChange={(e) => { set("txn_type", e.target.value as FormType); setErrors({}); }} />
      <SelectField label="Account" value={values.account_id} error={errors.account_id}
        options={[CHOOSE, ...(accounts.data ?? []).map((a) => ({ value: a.id, label: a.name }))]}
        onChange={(e) => set("account_id", e.target.value)} />
      <SelectField label="Instrument" value={values.instrument_id} error={errors.instrument_id}
        options={[CHOOSE, ...(instruments.data ?? []).filter((i) => i.exchange !== "INDEX").map((i) => ({ value: i.id, label: i.name }))]}
        onChange={(e) => set("instrument_id", e.target.value)} />
      <TextField label="Trade date" type="date" value={values.trade_date} error={errors.trade_date}
        onChange={(e) => set("trade_date", e.target.value)} />
      {fieldsFor(values.txn_type).map((field) => (
        <TextField key={field} label={FIELD_LABELS[field]} value={values[field]} error={errors[field]}
          inputMode={field === "ratio_from" || field === "ratio_to" ? "numeric" : "decimal"}
          onChange={(e) => set(field, e.target.value)} />
      ))}
      <TextField label="Notes" value={values.notes} onChange={(e) => set("notes", e.target.value)} />
      {create.isError && (
        <p role="alert" className="whitespace-pre-line text-sm text-rose-700 dark:text-rose-400">{errorMessage(create.error)}</p>
      )}
      <div className="flex justify-end gap-2 pt-1">
        <button type="button" onClick={onClose}
          className="rounded-lg border border-slate-300 px-4 py-2 text-sm dark:border-slate-700">Cancel</button>
        <button type="submit" disabled={create.isPending}
          className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">Save</button>
      </div>
    </form>
  );
}

/** The form lives inside the dialog, so closing it discards its state. */
export function NewTransactionDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog title="New transaction" open={open} onClose={onClose}>
      <NewTransactionForm onClose={onClose} />
    </Dialog>
  );
}
