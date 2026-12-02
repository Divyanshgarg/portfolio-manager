import { useEffect, useId, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { ThemeToggle } from "./ThemeToggle";

const PRIMARY = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/holdings", label: "Holdings", end: false },
  { to: "/accounts", label: "Accounts", end: false },
  { to: "/transactions", label: "Transactions", end: false },
];
const MORE = [
  { to: "/import", label: "Import" },
  { to: "/setup", label: "Setup" },
];

const tab = "py-3.5 text-center text-xs font-medium focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent";

/** The phone bottom bar; Import, Setup and Theme live behind "More". */
export function MobileNav() {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const panelId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const wrap = useRef<HTMLDivElement>(null);

  useEffect(() => setOpen(false), [pathname]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    const onPointer = (e: PointerEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const moreActive = MORE.some((m) => pathname.startsWith(m.to));

  return (
    <nav aria-label="Primary (mobile)"
      className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-5 border-t border-line bg-surface md:hidden">
      {PRIMARY.map((l) => (
        <NavLink key={l.to} to={l.to} end={l.end}
          className={({ isActive }) => `${tab} ${isActive ? "text-accent" : "text-muted"}`}>
          {l.label}
        </NavLink>
      ))}
      <div ref={wrap} className="relative grid">
        <button ref={button} type="button" aria-expanded={open} aria-controls={open ? panelId : undefined}
          onClick={() => setOpen((o) => !o)}
          className={`${tab} ${moreActive || open ? "text-accent" : "text-muted"}`}>
          More
        </button>
        {open && (
          <div id={panelId}
            onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOpen(false); }}
            className="absolute bottom-full right-0 mb-1 flex w-40 flex-col rounded-[3px] border border-line bg-surface py-1 shadow-lg">
            {MORE.map((m) => (
              <Link key={m.to} to={m.to} onClick={() => setOpen(false)}
                className="px-4 py-3 text-sm text-fg hover:bg-surface-alt focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent">
                {m.label}
              </Link>
            ))}
            <div className="flex items-center justify-between border-t border-line px-4 py-2 text-sm text-fg">
              <span>Theme</span>
              <span className="[&>button]:flex [&>button]:min-h-11 [&>button]:min-w-11 [&>button]:items-center [&>button]:justify-center"><ThemeToggle /></span>
            </div>
          </div>
        )}
      </div>
    </nav>
  );
}
