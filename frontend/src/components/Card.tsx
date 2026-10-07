import type { ReactNode } from "react";

export function Card({ title, children, className = "" }:
  { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 ${className}`}>
      {title && <h2 className="mb-3 text-sm font-medium text-slate-500 dark:text-slate-400">{title}</h2>}
      {children}
    </section>
  );
}

const TONES = {
  gain: "text-emerald-700 dark:text-emerald-400",
  loss: "text-rose-700 dark:text-rose-400",
  neutral: "",
};

export function Stat({ label, value, tone = "neutral", testId, sub }: {
  label: string; value: string; tone?: "gain" | "loss" | "neutral"; testId?: string; sub?: ReactNode;
}) {
  return (
    <Card>
      <p className="text-sm text-slate-500 dark:text-slate-400">{label}</p>
      <p data-testid={testId} className={`mt-1 text-2xl font-semibold tabular-nums ${TONES[tone]}`}>{value}</p>
      {sub && <div className="mt-1 text-sm tabular-nums">{sub}</div>}
    </Card>
  );
}
