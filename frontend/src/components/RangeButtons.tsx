import { type Range, RANGES } from "../lib/dates";

export function RangeButtons({ value, onChange }: { value: Range; onChange: (r: Range) => void }) {
  return (
    <div role="group" aria-label="Range" className="inline-flex rounded-[3px] border border-line p-0.5">
      {RANGES.map((r) => (
        <button key={r} type="button" aria-pressed={r === value} onClick={() => onChange(r)}
          className={`min-h-11 min-w-11 rounded-[3px] px-2.5 py-1 text-xs font-medium md:min-h-0 md:min-w-0 ${r === value
            ? "bg-surface-alt text-accent"
            : "text-muted hover:bg-surface-alt hover:text-fg"}`}>
          {r === "ALL" ? "All" : r}
        </button>
      ))}
    </div>
  );
}
