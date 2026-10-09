import { type FormEvent, useState } from "react";
import type { AssetClass, InstrumentCreate, ValuationMethod } from "../../api/client";
import { useCreateInstrument } from "../../api/queries";
import { Dialog } from "../../components/Dialog";
import { SelectField, TextField } from "../../components/Field";
import { errorMessage } from "../../components/States";
import { ASSET_CLASSES, EXCHANGES, VALUATION_METHODS } from "../../lib/enums";
import { assetClassLabel } from "../../lib/labels";

const CLASS_OPTIONS = ASSET_CLASSES.map((c) => ({ value: c, label: assetClassLabel(c) }));
const METHOD_OPTIONS = VALUATION_METHODS.map((m) => ({ value: m, label: m }));
const EXCHANGE_OPTIONS = EXCHANGES.map((x) => ({ value: x, label: x === "" ? "None" : x }));

interface Values {
  id: string; name: string; asset_class: AssetClass; valuation_method: ValuationMethod;
  isin: string; symbol: string; exchange: string; amfi_scheme_code: string;
}
const EMPTY: Values = {
  id: "", name: "", asset_class: ASSET_CLASSES[0] as AssetClass, valuation_method: "MARKET_PRICE",
  isin: "", symbol: "", exchange: "", amfi_scheme_code: "",
};
type Errors = Partial<Record<"id" | "name", string>>;

function validate(v: Values): Errors {
  const errors: Errors = {};
  if (!v.id.trim()) errors.id = "Required";
  if (!v.name.trim()) errors.name = "Required";
  return errors;
}

const orNull = (s: string): string | null => s.trim() || null;

function buildPayload(v: Values): InstrumentCreate {
  return {
    id: v.id.trim(), name: v.name.trim(), asset_class: v.asset_class, valuation_method: v.valuation_method,
    isin: orNull(v.isin), symbol: orNull(v.symbol), exchange: orNull(v.exchange),
    amfi_scheme_code: orNull(v.amfi_scheme_code),
  };
}

function AddInstrumentForm({ onClose }: { onClose: () => void }) {
  const create = useCreateInstrument();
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
      <SelectField label="Asset class" value={values.asset_class} options={CLASS_OPTIONS}
        onChange={(e) => set("asset_class", e.target.value as AssetClass)} />
      <SelectField label="Valuation method" value={values.valuation_method} options={METHOD_OPTIONS}
        onChange={(e) => set("valuation_method", e.target.value as ValuationMethod)} />
      <TextField label="ISIN" value={values.isin} onChange={(e) => set("isin", e.target.value)} />
      <div>
        <TextField label="Symbol" value={values.symbol} onChange={(e) => set("symbol", e.target.value)} />
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          For an index, set Exchange to INDEX and Symbol to the NSE index name, e.g. Nifty 50.
        </p>
      </div>
      <SelectField label="Exchange" value={values.exchange} options={EXCHANGE_OPTIONS}
        onChange={(e) => set("exchange", e.target.value)} />
      <TextField label="AMFI scheme code" value={values.amfi_scheme_code}
        onChange={(e) => set("amfi_scheme_code", e.target.value)} />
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
export function AddInstrumentDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog title="Add instrument" open={open} onClose={onClose}>
      <AddInstrumentForm onClose={onClose} />
    </Dialog>
  );
}
