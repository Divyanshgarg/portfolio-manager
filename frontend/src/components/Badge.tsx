import type { ReactNode } from "react";

const TONES = {
  warning: "border-loss/50 text-loss",
  info: "border-accent/50 text-accent",
  muted: "border-line text-muted",
  danger: "border-loss text-loss",
};

export function Badge({ tone, children, title }:
  { tone: keyof typeof TONES; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center rounded-full border px-1.5 py-px text-[11px] leading-4 ${TONES[tone]}`}>
      {children}
    </span>
  );
}
