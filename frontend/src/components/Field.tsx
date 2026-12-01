import { type InputHTMLAttributes, type SelectHTMLAttributes, useId } from "react";

const CONTROL = "mt-1 block w-full rounded-[3px] border border-line bg-surface px-3 py-2 text-sm text-fg " +
  "focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent";

function FieldError({ id, error }: { id: string; error?: string }) {
  return error ? <p id={id} className="mt-1 text-sm text-loss">{error}</p> : null;
}

export function TextField({ label, error, ...input }:
  { label: string; error?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div className="block">
      <label htmlFor={id} className="text-[11px] font-medium uppercase tracking-wide text-muted">{label}</label>
      <input {...input} id={id} aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        className={`${CONTROL} ${input.className ?? ""}`} />
      <FieldError id={`${id}-error`} error={error} />
    </div>
  );
}

export function SelectField({ label, error, options, ...select }: {
  label: string; error?: string; options: { value: string; label: string }[];
} & SelectHTMLAttributes<HTMLSelectElement>) {
  const id = useId();
  return (
    <div className="block">
      <label htmlFor={id} className="text-[11px] font-medium uppercase tracking-wide text-muted">{label}</label>
      <select {...select} id={id} aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        className={`${CONTROL} ${select.className ?? ""}`}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <FieldError id={`${id}-error`} error={error} />
    </div>
  );
}
