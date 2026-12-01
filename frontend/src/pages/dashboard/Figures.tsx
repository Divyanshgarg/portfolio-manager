import type { ReactNode } from "react";
import { Card } from "../../components/Card";

export function BigFigure({ label, value, testId, sub }: { label: string; value: string; testId: string; sub?: ReactNode }) {
  return (
    <Card>
      <p className="text-[11px] uppercase tracking-wide text-muted">{label}</p>
      <p data-testid={testId} className="mt-1 text-[30px] font-light leading-9 tabular-nums text-strong">{value}</p>
      {sub && <div className="mt-1 text-sm">{sub}</div>}
    </Card>
  );
}

/** `hint` shows on hover over the label. */
export function Figure({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <Card>
      <p title={hint} className="text-[11px] uppercase tracking-wide text-muted">{label}</p>
      <div className="mt-1 text-base tabular-nums text-strong">{children}</div>
    </Card>
  );
}
