// Pure helpers for the full-time recap (tested in tests/unit/recap.test.ts).
import type { RecapSummary } from "../api/types";

const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);

/** One-line summary that always shows the base rate next to the hit count. */
export function summaryLine(s: RecapSummary): string {
  if (s.n_alerts === 0) return "No alerts fired in this match, so there is nothing to follow up.";
  const share = s.with_shot_in_channel / s.n_alerts;
  return (
    `${s.n_alerts} alert${s.n_alerts === 1 ? "" : "s"}: ${s.with_shot_in_channel} (${pct(share)}) followed by a shot from the same channel within 10′, ` +
    `against a base rate of ${pct(s.mean_base_rate_shot_in_channel)} for any 10′ window in this match. ` +
    `${s.with_goal_conceded} followed by a goal conceded, ${s.with_sub_by_team} by a substitution and ${s.with_shift_by_team} by a tactical shift from the alerted team.`
  );
}

export type MarkerShape = "circle" | "ring" | "square" | "diamond";
export function markerShape(kind: string, inChannel: boolean): MarkerShape {
  if (kind === "substitution") return "square";
  if (kind === "tactical_shift") return "diamond";
  return inChannel || kind === "goal" ? "circle" : "ring";
}
