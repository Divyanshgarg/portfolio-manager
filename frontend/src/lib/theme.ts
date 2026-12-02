import { useCallback, useEffect, useSyncExternalStore } from "react";

export type ThemeChoice = "light" | "dark" | "system";

const KEY = "ledger.theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

function isChoice(v: unknown): v is ThemeChoice {
  return v === "light" || v === "dark" || v === "system";
}

const CHANGED = "ledger:theme";
// The last choice made this session, for when storage is blocked.
let remembered: ThemeChoice | null = null;

export function readTheme(): ThemeChoice {
  try {
    const stored = localStorage.getItem(KEY);
    return isChoice(stored) ? stored : "system";
  } catch {
    return remembered ?? "system";
  }
}

function isDark(choice: ThemeChoice): boolean {
  return choice === "dark" || (choice === "system" && window.matchMedia(DARK_QUERY).matches);
}

function paint(choice: ThemeChoice): void {
  const dark = isDark(choice);
  const root = document.documentElement;
  root.classList.toggle("dark", dark);
  root.style.colorScheme = dark ? "dark" : "light";
}

/** Applies the choice to <html> and persists it. Keep in sync with public/theme-init.js. */
export function applyTheme(choice: ThemeChoice): void {
  paint(choice);
  remembered = choice;
  try {
    localStorage.setItem(KEY, choice);
  } catch {
    // Storage blocked: the choice still applies for this session.
  }
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function useTheme(): [ThemeChoice, (c: ThemeChoice) => void] {
  // One store for every toggle, so a hidden one never repaints with a stale choice.
  const choice = useSyncExternalStore(subscribe, readTheme, () => "system" as ThemeChoice);

  // Paint whatever the choice is now. theme-init.js normally did this before first paint;
  // this keeps the page right if that script was missing or the choice changed elsewhere.
  useEffect(() => paint(choice), [choice]);

  useEffect(() => {
    if (choice !== "system") return;
    const mq = window.matchMedia(DARK_QUERY);
    const onChange = () => paint("system");
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [choice]);

  const set = useCallback((c: ThemeChoice) => applyTheme(c), []);

  return [choice, set];
}
