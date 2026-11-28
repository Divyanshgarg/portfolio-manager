import { NavLink, Outlet } from "react-router";

const LINKS = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/holdings", label: "Holdings", end: false },
  { to: "/transactions", label: "Transactions", end: false },
  { to: "/setup", label: "Setup", end: false },
];

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-lg px-3 py-2 text-sm font-medium ${isActive
    ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
    : "text-slate-600 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"}`;

export function AppShell() {
  return (
    <div className="min-h-screen md:flex">
      <aside className="hidden w-56 shrink-0 border-r border-slate-200 p-4 md:block dark:border-slate-800">
        <p className="mb-6 px-3 text-lg font-semibold">Ledger</p>
        <nav aria-label="Primary" className="flex flex-col gap-1">
          {LINKS.map((l) => <NavLink key={l.to} to={l.to} end={l.end} className={linkClass}>{l.label}</NavLink>)}
        </nav>
      </aside>
      <main className="mx-auto w-full max-w-6xl flex-1 p-4 pb-24 md:p-8">
        <Outlet />
      </main>
      <nav aria-label="Primary (mobile)"
        className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 border-t border-slate-200 bg-white md:hidden dark:border-slate-800 dark:bg-slate-900">
        {LINKS.map((l) => (
          <NavLink key={l.to} to={l.to} end={l.end}
            className={({ isActive }) => `py-3.5 text-center text-xs font-medium ${isActive ? "text-sky-700 dark:text-sky-400" : "text-slate-500"}`}>
            {l.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
