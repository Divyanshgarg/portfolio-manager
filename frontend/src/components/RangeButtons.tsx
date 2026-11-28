import { type Range, RANGES } from "../lib/dates";

export function RangeButtons({ value, onChange }: { value: Range; onChange: (r: Range) => void }) {
  return (
    <div role="group" aria-label="Range" className="inline-flex rounded-lg border border-slate-200 p-0.5 dark:border-slate-700">
      {RANGES.map((r) => (
        <button key={r} type="button" aria-pressed={r === value} onClick={() => onChange(r)}
          className={`min-h-11 min-w-11 rounded-md px-2.5 py-1 text-xs font-medium md:min-h-0 md:min-w-0 ${r === value
            ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
            : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
          {r === "ALL" ? "All" : r}
        </button>
      ))}
    </div>
  );
}
