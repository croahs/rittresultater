// The numbers a save sends are worked out in the browser, so they are checked against the whole-ride
// summaries intervals.icu gives for the same account and date. Over the race window, power and speed
// sit a bit above the whole file (no dead time before the start or after the finish), so the bands are
// wide enough for that but not for made-up numbers. Used by functions/api/power.ts.

import type { ActivitySummary } from "./lib";

export type Row = { race_key: string; np: number; ap: number };
export type In = { race_key: string; np?: unknown; ap?: unknown; speed?: unknown; km?: unknown };
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const within = (v: number, ref: number | undefined, lo: number, hi: number) => !!ref && v >= ref * lo && v <= ref * hi;

export function checkPower(r: In, acts: ActivitySummary[]): Row | null {
  const np = num(r.np), ap = num(r.ap);
  if (np == null || ap == null || !Number.isInteger(np) || !Number.isInteger(ap) || ap > np + 5) return null;
  return acts.some((a) => within(np, a.icu_weighted_avg_watts, 0.85, 1.5) && within(ap, a.icu_average_watts, 0.85, 1.7))
    ? { race_key: r.race_key, np, ap } : null;
}
export function checkSpeed(r: In, acts: ActivitySummary[]): number | null {
  const v = num(r.speed);
  return v != null && acts.some((a) => within(v, (a.average_speed || 0) * 3.6, 0.85, 1.6)) ? v : null;
}
export function checkKm(r: In, acts: ActivitySummary[]): number | null {
  const km = num(r.km);
  return km != null && km > 0 && acts.some((a) => km * 1000 <= (a.distance || 0) * 1.02) ? km : null;
}
