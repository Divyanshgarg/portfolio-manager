import { useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router";
import { useMediaQuery } from "../lib/useMediaQuery";
import { Dialog } from "./Dialog";
import { HoldingsPanel } from "./HoldingsPanel";
import { MobileNav } from "./MobileNav";
import { SEARCH_INPUT_ID } from "./Search";
import { TopBar } from "./TopBar";

export function AppShell() {
  const docked = useMediaQuery("(min-width: 1100px)");
  const tablet = useMediaQuery("(min-width: 768px)");
  const [slideOver, setSlideOver] = useState(false);
  const { pathname } = useLocation();

  useEffect(() => setSlideOver(false), [pathname]);
  useEffect(() => { if (docked) setSlideOver(false); }, [docked]);

  // ⌘K / Ctrl+K focuses search from anywhere (opens the slide-over when the panel is collapsed).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "k") return;
      // Another modal (a form, a confirmation) owns the keyboard; the slide-over itself does not count.
      const modals = document.querySelectorAll('[aria-modal="true"]').length;
      if (!tablet || modals > (slideOver ? 1 : 0)) return;
      e.preventDefault();
      // Docked, or the slide-over is already open: search is on screen. Otherwise open the slide-over.
      if (docked || slideOver) document.getElementById(SEARCH_INPUT_ID)?.focus();
      else setSlideOver(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [docked, tablet, slideOver]);

  return (
    <div className="min-h-screen bg-canvas text-fg">
      <TopBar onOpenHoldings={() => setSlideOver(true)} />
      <div className="flex pt-12">
        {docked && (
          <HoldingsPanel className="sticky top-12 h-[calc(100vh-3rem)] w-[300px] shrink-0 border-r border-line" />
        )}
        <main className="mx-auto w-full min-w-0 max-w-6xl flex-1 p-4 pb-24 md:p-8">
          <Outlet />
        </main>
      </div>
      <MobileNav />
      {!docked && (
        <Dialog title="Holdings" variant="drawer" open={slideOver} onClose={() => setSlideOver(false)}>
          <HoldingsPanel autoFocusSearch className="h-full" />
        </Dialog>
      )}
    </div>
  );
}
