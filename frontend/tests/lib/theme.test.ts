import { readFileSync } from "node:fs";
import { createElement } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ThemeToggle } from "../../src/components/ThemeToggle";
import { applyTheme, readTheme } from "../../src/lib/theme";

type Listener = () => void;

function mockMatchMedia(initialDark: boolean) {
  let dark = initialDark;
  const listeners = new Set<Listener>();
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    get matches() {
      return query.includes("dark") && dark;
    },
    media: query,
    addEventListener: (_: string, l: Listener) => listeners.add(l),
    removeEventListener: (_: string, l: Listener) => listeners.delete(l),
  })) as unknown as typeof window.matchMedia;
  return (next: boolean) => {
    dark = next;
    listeners.forEach((l) => l());
  };
}

const root = document.documentElement;

beforeEach(() => {
  localStorage.clear();
  root.classList.remove("dark");
  root.style.colorScheme = "";
  mockMatchMedia(false);
});
afterEach(() => vi.restoreAllMocks());

describe("theme", () => {
  it("readTheme defaults to system", () => {
    expect(readTheme()).toBe("system");
  });

  it("readTheme ignores a corrupt stored value", () => {
    localStorage.setItem("ledger.theme", "purple");
    expect(readTheme()).toBe("system");
  });

  it('applyTheme("dark") adds the class and stores it', () => {
    applyTheme("dark");
    expect(root.classList.contains("dark")).toBe(true);
    expect(root.style.colorScheme).toBe("dark");
    expect(localStorage.getItem("ledger.theme")).toBe("dark");
    expect(readTheme()).toBe("dark");
  });

  it('applyTheme("light") removes the class even when the OS is dark', () => {
    mockMatchMedia(true);
    root.classList.add("dark");
    applyTheme("light");
    expect(root.classList.contains("dark")).toBe(false);
    expect(root.style.colorScheme).toBe("light");
  });

  it("system follows prefers-color-scheme", () => {
    mockMatchMedia(true);
    applyTheme("system");
    expect(root.classList.contains("dark")).toBe(true);
    mockMatchMedia(false);
    applyTheme("system");
    expect(root.classList.contains("dark")).toBe(false);
    expect(root.style.colorScheme).toBe("light");
  });
});

describe("theme-init.js", () => {
  const source = readFileSync("public/theme-init.js", "utf8");
  const run = () => new Function(source)();

  it("applies the stored choice before render", () => {
    localStorage.setItem("ledger.theme", "dark");
    run();
    expect(root.classList.contains("dark")).toBe(true);
    expect(root.style.colorScheme).toBe("dark");
  });

  it("follows a dark OS when nothing is stored, so existing dark: classes keep working", () => {
    mockMatchMedia(true);
    run();
    expect(root.classList.contains("dark")).toBe(true);
  });

  it("stored light wins over a dark OS", () => {
    mockMatchMedia(true);
    localStorage.setItem("ledger.theme", "light");
    run();
    expect(root.classList.contains("dark")).toBe(false);
    expect(root.style.colorScheme).toBe("light");
  });
});

describe("ThemeToggle", () => {
  it("paints the theme itself on mount, even if the bootstrap script never ran", () => {
    mockMatchMedia(true);   // system is dark, nothing stored, <html> still unpainted
    render(createElement(ThemeToggle));
    expect(root.classList.contains("dark")).toBe(true);
    expect(root.style.colorScheme).toBe("dark");
  });

  it("cycles light, dark, system and updates its label", () => {
    localStorage.setItem("ledger.theme", "light");
    render(createElement(ThemeToggle));
    const button = () => screen.getByRole("button");
    expect(button()).toHaveAccessibleName("Theme: Light");
    fireEvent.click(button());
    expect(button()).toHaveAccessibleName("Theme: Dark");
    expect(root.classList.contains("dark")).toBe(true);
    fireEvent.click(button());
    expect(button()).toHaveAccessibleName("Theme: System");
    fireEvent.click(button());
    expect(button()).toHaveAccessibleName("Theme: Light");
    expect(root.classList.contains("dark")).toBe(false);
  });

  it("keeps two toggles in step", () => {
    localStorage.setItem("ledger.theme", "light");
    render(createElement("div", null, createElement(ThemeToggle), createElement(ThemeToggle)));
    const [first, second] = screen.getAllByRole("button");

    fireEvent.click(first);

    expect(first).toHaveAccessibleName("Theme: Dark");
    expect(second).toHaveAccessibleName("Theme: Dark");
  });

  it("follows OS changes while on system", () => {
    const setOsDark = mockMatchMedia(false);
    render(createElement(ThemeToggle));
    expect(root.classList.contains("dark")).toBe(false);
    setOsDark(true);
    expect(root.classList.contains("dark")).toBe(true);
  });
});
