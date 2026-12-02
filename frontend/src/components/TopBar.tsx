import { Link, NavLink } from "react-router";
import { Ticker } from "./Ticker";
import { ThemeToggle } from "./ThemeToggle";
import { inDesktopApp } from "../lib/desktop";

export const TABS = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/holdings", label: "Holdings", end: false },
  { to: "/accounts", label: "Accounts", end: false },
  { to: "/transactions", label: "Transactions", end: false },
  { to: "/import", label: "Import", end: false },
  { to: "/setup", label: "Setup", end: false },
];

const tabClass = ({ isActive }: { isActive: boolean }) =>
  `flex h-12 items-center border-b-2 px-3 text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent ${isActive
    ? "border-accent text-accent"
    : "border-transparent text-muted hover:text-strong"}`;

/**
 * Fixed 48px bar: wordmark, ticker, tabs and theme toggle. Tabs move to the bottom bar below md.
 * In the desktop app it is also the window's title bar: the macOS traffic lights sit over its
 * left end, and its empty space drags the window (double-click zooms).
 */
export function TopBar({ onOpenHoldings }: { onOpenHoldings?: () => void }) {
  const desktop = inDesktopApp();
  return (
    <header
      {...(desktop ? { "data-tauri-drag-region": "" } : {})}
      className={`fixed inset-x-0 top-0 z-40 flex h-12 select-none items-center gap-4 border-b border-line bg-surface pr-4 ${desktop ? "pl-[84px]" : "pl-4"}`}>
      <Link to="/" className="rounded-sm text-lg font-semibold text-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
        Ledger
      </Link>
      <button type="button" onClick={onOpenHoldings}
        className="hidden h-8 items-center rounded-[3px] border border-line px-3 text-sm text-fg hover:bg-surface-alt focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent md:flex min-[1100px]:hidden">
        Holdings
      </button>
      <Ticker />
      <nav aria-label="Primary" className="ml-auto hidden shrink-0 items-center whitespace-nowrap md:flex">
        {TABS.map((t) => <NavLink key={t.to} to={t.to} end={t.end} className={tabClass}>{t.label}</NavLink>)}
      </nav>
      <div className="ml-auto hidden md:ml-2 md:block"><ThemeToggle /></div>
    </header>
  );
}
