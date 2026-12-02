/**
 * Whether this page is running inside the Ledger desktop app (Tauri), which
 * injects `__TAURI_INTERNALS__`. There the window has no native title bar,
 * so the top bar stands in for it.
 */
export const inDesktopApp = (): boolean =>
  typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
