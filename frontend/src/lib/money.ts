/**
 * Money and quantities arrive from the API as decimal strings and stay that
 * way. Everything here works on the digits, via BigInt, never on a JS number:
 * a float cannot hold 0.1 exactly, and a portfolio total must not drift.
 */

export const DASH = "—";

const DECIMAL = /^(-)?(\d+)(?:\.(\d+))?$/;

interface Parsed {
  negative: boolean;
  units: bigint; // the digits without the point
  scale: number; // digits after the point
}

function parse(value: string): Parsed {
  const m = DECIMAL.exec(value);
  if (!m) throw new Error(`not a decimal string: ${JSON.stringify(value)}`);
  const [, minus, int, frac = ""] = m;
  return { negative: minus === "-", units: BigInt(int + frac), scale: frac.length };
}

/** The magnitude at `places` decimals, rounded half up. */
function rescale(p: Parsed, places: number): bigint {
  if (p.scale <= places) return p.units * 10n ** BigInt(places - p.scale);
  const divisor = 10n ** BigInt(p.scale - places);
  const quotient = p.units / divisor;
  return (p.units % divisor) * 2n >= divisor ? quotient + 1n : quotient;
}

/** 1234567 → 12,34,567: the last three digits, then pairs. */
function groupIndian(int: string): string {
  if (int.length <= 3) return int;
  const head = int.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${head},${int.slice(-3)}`;
}

function digits(units: bigint, places: number): string {
  const s = units.toString().padStart(places + 1, "0");
  const int = groupIndian(s.slice(0, s.length - places));
  return places > 0 ? `${int}.${s.slice(s.length - places)}` : int;
}

function signed(body: string, negative: boolean, units: bigint, showPlus: boolean): string {
  if (units === 0n) return body;
  if (negative) return `-${body}`;
  return showPlus ? `+${body}` : body;
}

export interface MoneyOptions {
  places?: number;
  signed?: boolean;
}

export function formatINR(
  value: string | null | undefined,
  { places = 2, signed: showPlus = false }: MoneyOptions = {},
): string {
  if (value == null) return DASH;
  const p = parse(value);
  const units = rescale(p, places);
  return signed(`₹${digits(units, places)}`, p.negative, units, showPlus);
}

/**
 * A per-unit price at the precision its source gave: two places at least, four
 * at most, counting only significant fractional digits. A NAV of 812.3456 keeps
 * its digits; 737.2500 and a whole-rupee quote show as .25 and .00.
 */
export function formatPrice(value: string | null | undefined): string {
  if (value == null) return DASH;
  const p = parse(value);
  // The API pads every price to four places; only the significant digits count.
  const significant = p.scale - (/0*$/.exec(value.split(".")[1] ?? "")?.[0].length ?? 0);
  const places = Math.min(4, Math.max(2, significant));
  const units = rescale(p, places);
  return signed(`₹${digits(units, places)}`, p.negative, units, false);
}

/** An index level: plain points, two places, Indian grouping, no currency sign. */
export function formatPoints(
  value: string | null | undefined,
  { signed: showPlus = false }: { signed?: boolean } = {},
): string {
  if (value == null) return DASH;
  const p = parse(value);
  const units = rescale(p, 2);
  return signed(digits(units, 2), p.negative, units, showPlus);
}

export function formatQty(value: string | null | undefined): string {
  if (value == null) return DASH;
  const m = DECIMAL.exec(value);
  if (!m) throw new Error(`not a decimal string: ${JSON.stringify(value)}`);
  const [, minus, int, frac = ""] = m;
  const trimmed = frac.replace(/0+$/, "");
  const body = groupIndian(int.replace(/^0+(?=\d)/, "")) + (trimmed ? `.${trimmed}` : "");
  return minus && body !== "0" ? `-${body}` : body;
}

export function formatPct(
  value: string | null | undefined,
  { signed: showPlus = false }: { signed?: boolean } = {},
): string {
  if (value == null) return DASH;
  const p = parse(value);
  const units = rescale(p, 2);
  return signed(`${digits(units, 2)}%`, p.negative, units, showPlus);
}

function signedUnits(p: Parsed, scale: number): bigint {
  const magnitude = p.units * 10n ** BigInt(scale - p.scale);
  return p.negative ? -magnitude : magnitude;
}

export function compareDecimal(a: string, b: string): -1 | 0 | 1 {
  const pa = parse(a);
  const pb = parse(b);
  const scale = Math.max(pa.scale, pb.scale);
  const va = signedUnits(pa, scale);
  const vb = signedUnits(pb, scale);
  return va < vb ? -1 : va > vb ? 1 : 0;
}

export function signOf(value: string | null | undefined): -1 | 0 | 1 {
  if (value == null) return 0;
  const p = parse(value);
  if (p.units === 0n) return 0;
  return p.negative ? -1 : 1;
}
