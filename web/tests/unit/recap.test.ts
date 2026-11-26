import { describe, expect, it } from "vitest";
import { markerShape, summaryLine } from "../../src/lib/charts/recap";

describe("recap helpers", () => {
  it("always states the base rate next to the hit count", () => {
    const line = summaryLine({ n_alerts: 5, with_shot_in_channel: 2, with_goal_conceded: 1, with_sub_by_team: 3, with_shift_by_team: 0, mean_base_rate_shot_in_channel: 0.31 });
    expect(line).toContain("2 (40%) followed by a shot from the same channel");
    expect(line).toContain("base rate of 31%");
    expect(summaryLine({ n_alerts: 0, with_shot_in_channel: 0, with_goal_conceded: 0, with_sub_by_team: 0, with_shift_by_team: 0, mean_base_rate_shot_in_channel: null })).toMatch(/No alerts/);
  });
  it("encodes kind and channel in the marker shape", () => {
    expect(markerShape("shot", true)).toBe("circle");
    expect(markerShape("shot", false)).toBe("ring");
    expect(markerShape("goal", false)).toBe("circle");
    expect(markerShape("substitution", false)).toBe("square");
    expect(markerShape("tactical_shift", false)).toBe("diamond");
  });
});
