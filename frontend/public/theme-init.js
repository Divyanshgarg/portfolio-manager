// Runs in <head> before the app bundle so the first paint already has the right theme.
// Same resolution as applyTheme in src/lib/theme.ts. External file: Tauri CSP is script-src 'self'.
/* global window, document, localStorage */
(function () {
  var choice = "system";
  try {
    var stored = localStorage.getItem("ledger.theme");
    if (stored === "light" || stored === "dark" || stored === "system") choice = stored;
  } catch {
    // Storage blocked: fall back to system.
  }
  var dark =
    choice === "dark" ||
    (choice === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  var root = document.documentElement;
  root.classList.toggle("dark", dark);
  root.style.colorScheme = dark ? "dark" : "light";
})();
