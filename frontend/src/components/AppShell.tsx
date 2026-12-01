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
      if (document.querySelector("dialog[open]")) return;
      e.preventDefault();
      if (docked) document.getElementById(SEARCH_INPUT_ID)?.focus();
      else if (tablet) setSlideOver(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [docked, tablet]);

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
        <Dialog title="Holdings" open={slideOver} onClose={() => setSlideOver(false)}>
          <HoldingsPanel autoFocusSearch className="-mx-5 -mb-5 max-h-[70vh]" />
        </Dialog>
      )}
    </div>
  );
}
