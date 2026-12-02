import type { ButtonHTMLAttributes } from "react";

const VARIANTS = {
  primary: "border border-accent bg-accent text-on-accent hover:opacity-90",
  secondary: "border border-line bg-surface text-fg hover:bg-surface-alt",
  danger: "border border-loss bg-loss text-on-loss hover:opacity-90",
  ghost: "border border-transparent bg-transparent text-accent hover:bg-surface-alt",
};

export function Button({ variant, className = "", type = "button", ...props }:
  { variant: keyof typeof VARIANTS } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button {...props} type={type}
      className={`inline-flex min-h-11 items-center justify-center gap-1 rounded-[3px] px-3 py-1.5 text-sm font-medium md:min-h-0 ` +
        `focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ` +
        `disabled:cursor-not-allowed disabled:opacity-50 ${VARIANTS[variant]} ${className}`} />
  );
}
