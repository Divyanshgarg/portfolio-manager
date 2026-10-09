import { type FormEvent, useState } from "react";
import type { AccountCreate, AccountType } from "../../api/client";
import { useCreateAccount } from "../../api/queries";
import { Dialog } from "../../components/Dialog";
import { SelectField, TextField } from "../../components/Field";
import { errorMessage } from "../../components/States";
import { ACCOUNT_TYPES } from "../../lib/enums";

const TYPE_OPTIONS = ACCOUNT_TYPES.map((t) => ({ value: t, label: t }));

interface Values { id: string; name: string; institution: string; account_type: AccountType; opened_on: string }
const EMPTY: Values = { id: "", name: "", institution: "", account_type: ACCOUNT_TYPES[0] as AccountType, opened_on: "" };
type Errors = Partial<Record<"id" | "name" | "institution", string>>;

function validate(v: Values): Errors {
  const errors: Errors = {};
  if (!v.id.trim()) errors.id = "Required";
  if (!v.name.trim()) errors.name = "Required";
  if (!v.institution.trim()) errors.institution = "Required";
  return errors;
}

function buildPayload(v: Values): AccountCreate {
  return {
    id: v.id.trim(), name: v.name.trim(), institution: v.institution.trim(), account_type: v.account_type,
    ...(v.opened_on ? { opened_on: v.opened_on } : {}),
  };
}

function AddAccountForm({ onClose }: { onClose: () => void }) {
  const create = useCreateAccount();
  const [values, setValues] = useState<Values>(EMPTY);
  const [errors, setErrors] = useState<Errors>({});

  const set = <K extends keyof Values>(key: K, value: Values[K]) => setValues((v) => ({ ...v, [key]: value }));

  function submit(e: FormEvent) {
    e.preventDefault();
    const found = validate(values);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    create.mutate(buildPayload(values), { onSuccess: onClose });
  }

  return (
    <form noValidate onSubmit={submit} className="space-y-3">
      <TextField label="ID" value={values.id} error={errors.id} onChange={(e) => set("id", e.target.value)} />
      <TextField label="Name" value={values.name} error={errors.name} onChange={(e) => set("name", e.target.value)} />
      <TextField label="Institution" value={values.institution} error={errors.institution}
        onChange={(e) => set("institution", e.target.value)} />
      <SelectField label="Type" value={values.account_type} options={TYPE_OPTIONS}
        onChange={(e) => set("account_type", e.target.value as AccountType)} />
      <TextField label="Opened on" type="date" value={values.opened_on}
        onChange={(e) => set("opened_on", e.target.value)} />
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
export function AddAccountDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog title="Add account" open={open} onClose={onClose}>
      <AddAccountForm onClose={onClose} />
    </Dialog>
  );
}
