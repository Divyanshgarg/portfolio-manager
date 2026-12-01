import type { ReactNode } from "react";

export function Card({ title, children, className = "" }:
  { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-[4px] border border-line bg-surface p-4 ${className}`}>
      {title && <h2 className="mb-3 text-[11px] font-medium uppercase tracking-wide text-muted">{title}</h2>}
      {children}
    </section>
  );
}

const TONES = {
  gain: "text-gain",
  loss: "text-loss",
  neutral: "text-strong",
};

export function Stat({ label, value, tone = "neutral", testId, sub }: {
  label: string; value: string; tone?: "gain" | "loss" | "neutral"; testId?: string; sub?: ReactNode;
}) {
  return (
    <Card>
      <p className="text-[11px] uppercase tracking-wide text-muted">{label}</p>
      <p data-testid={testId} className={`mt-1 text-2xl font-light tabular-nums ${TONES[tone]}`}>{value}</p>
      {sub && <div className="mt-1 text-sm tabular-nums">{sub}</div>}
    </Card>
  );
}
