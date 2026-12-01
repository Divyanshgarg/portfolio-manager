import { Outlet } from "react-router";
import { MobileNav } from "./MobileNav";
import { TopBar } from "./TopBar";

export function AppShell() {
  return (
    <div className="min-h-screen bg-canvas text-fg">
      <TopBar />
      {/* Below the 48px top bar; Task 8's holdings panel goes in a sibling column left of <main>. */}
      <div className="flex pt-12">
        <main className="mx-auto w-full min-w-0 max-w-6xl flex-1 p-4 pb-24 md:p-8">
          <Outlet />
        </main>
      </div>
      <MobileNav />
    </div>
  );
}
