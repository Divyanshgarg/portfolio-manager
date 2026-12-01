import { useEffect, useState } from "react";

export interface ChartColors {
  line: string;
  grid: string;
  axis: string;
  accent: string;
  gain: string;
  loss: string;
  /** Allocation slices: the accent, progressively mixed into the surface. */
  series: string[];
}

const SERIES_WEIGHTS = [100, 80, 62, 46, 34, 24];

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
    series: SERIES_WEIGHTS.map((w) =>
      w === 100 ? accent : `color-mix(in srgb, ${accent} ${w}%, ${surface})`),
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
