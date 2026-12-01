import { type ThemeChoice, useTheme } from "../lib/theme";

const NEXT: Record<ThemeChoice, ThemeChoice> = { light: "dark", dark: "system", system: "light" };
const LABEL: Record<ThemeChoice, string> = { light: "Light", dark: "Dark", system: "System" };
const ICON: Record<ThemeChoice, string> = { light: "☀", dark: "☾", system: "◐" };

export function ThemeToggle() {
  const [choice, setChoice] = useTheme();
  return (
    <button
      type="button"
      aria-label={`Theme: ${LABEL[choice]}`}
      title={`Theme: ${LABEL[choice]}`}
      onClick={() => setChoice(NEXT[choice])}
      className="rounded-sm px-2 py-1 text-muted hover:text-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
    >
      <span aria-hidden="true">{ICON[choice]}</span>
    </button>
  );
}
