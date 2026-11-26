// Number and clock formatting. Every number on screen goes through here, so precision
// and units stay consistent (docs/FRONTEND_DESIGN.md).

const REGULATION_END: Record<number, number> = { 1: 45, 2: 90, 3: 105, 4: 120 };

/** Broadcast minute from StatsBomb-style period + elapsed minute (mirrors data.clock.display_minute). */
export function displayMinute(period: number, minute: number): string {
  const shown = minute + 1;
  const end = REGULATION_END[period];
  if (end !== undefined && shown > end) return `${end}+${shown - end}'`;
  return `${shown}'`;
}

/** Elapsed match clock as mm:ss (used on the scrubber). */
export function clock(matchSecond: number): string {
  const s = Math.max(0, Math.floor(matchSecond));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

const dash = "–";

export function fixed(v: number | null | undefined, digits: number): string {
  if (v === null || v === undefined || Number.isNaN(v)) return dash;
  const out = v.toFixed(digits);
  return out === `-${(0).toFixed(digits)}` ? (0).toFixed(digits) : out;
}

export const xt = (v: number | null | undefined, digits = 3) => fixed(v, digits);
export const metres = (v: number | null | undefined) => (v == null ? dash : `${fixed(v, 1)} m`);
export const ppda = (v: number | null | undefined) => fixed(v, 1);
export const rate = (v: number | null | undefined) => fixed(v, 1);
export const z = (v: number | null | undefined) => fixed(v, 1);
export const ms = (v: number | null | undefined) => (v == null ? dash : `${Math.round(v)} ms`);
export const pct = (v: number | null | undefined) => (v == null ? dash : `${Math.round(v * 100)}%`);

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "Sat 2 Jan 2016" from an ISO date; locale-independent so tests and screenshots are stable. */
export function matchDate(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  return `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** "2 Jan 2016" (boundary banners). */
export function shortDate(iso: string): string {
  return matchDate(iso).slice(4);
}
