import { useCallback, useEffect, useState } from "react";

export type ThemeChoice = "light" | "dark" | "system";

const KEY = "ledger.theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

function isChoice(v: unknown): v is ThemeChoice {
  return v === "light" || v === "dark" || v === "system";
}

export function readTheme(): ThemeChoice {
  try {
    const stored = localStorage.getItem(KEY);
    return isChoice(stored) ? stored : "system";
  } catch {
    return "system";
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
  try {
    localStorage.setItem(KEY, choice);
  } catch {
    // Storage blocked: the choice still applies for this session.
  }
}

export function useTheme(): [ThemeChoice, (c: ThemeChoice) => void] {
  const [choice, setChoice] = useState<ThemeChoice>(readTheme);

  useEffect(() => {
    if (choice !== "system") return;
    const mq = window.matchMedia(DARK_QUERY);
    const onChange = () => paint("system");
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [choice]);

  const set = useCallback((c: ThemeChoice) => {
    applyTheme(c);
    setChoice(c);
  }, []);

  return [choice, set];
}
