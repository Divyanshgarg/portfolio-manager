import { useEffect, useState } from "react";

export interface ChartColors {
  line: string;
  grid: string;
  axis: string;
  accent: string;
  gain: string;
  loss: string;
  /** Allocation slices: the accent blended toward the surface, as hex. */
  series: string[];
}

const SERIES_WEIGHTS = [100, 82, 66, 52, 40, 30, 22];

const HEX = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i;

/** Blends `fg` over `bg` at `weight` percent, as a concrete #rrggbb (no color-mix: old WebKit). */
function blend(fg: string, bg: string, weight: number): string {
  const a = HEX.exec(fg);
  if (!a) return fg;
  const b = HEX.exec(bg) ?? HEX.exec("#ffffff")!;
  const mixed = [1, 2, 3].map((i) => {
    const v = Math.round((parseInt(a[i], 16) * weight + parseInt(b[i], 16) * (100 - weight)) / 100);
    return v.toString(16).padStart(2, "0");
  });
  return `#${mixed.join("")}`;
}

/** Reads the design tokens as currently resolved on <html>. */
export function chartColors(): ChartColors {
  const style = getComputedStyle(document.documentElement);
  const v = (name: string) => style.getPropertyValue(name).trim();
  const accent = v("--accent");
  const surface = v("--surface");
  return {
    line: accent,
    grid: v("--line"),
    axis: v("--muted"),
    accent,
    gain: v("--gain"),
    loss: v("--loss"),
    series: SERIES_WEIGHTS.map((w) => (w === 100 ? accent : blend(accent, surface, w))),
  };
}

/** Chart colours that follow the light/dark class on <html>. */
export function useChartColors(): ChartColors {
  const [colors, setColors] = useState(chartColors);
  useEffect(() => {
    const observer = new MutationObserver(() => setColors(chartColors()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    setColors(chartColors());
    return () => observer.disconnect();
  }, []);
  return colors;
}
