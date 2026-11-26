import { describe, expect, it } from "vitest";
import { BANDS, channelFor, metresToX, MIRROR, niceMax, seqStep, toPerspective } from "../../src/lib/charts/pitch";

describe("pitch geometry", () => {
  it("bands match data/pitch.py lane boundaries", () => {
    expect(BANDS.left).toEqual([0, 18]);
    expect(BANDS.centre).toEqual([30, 50]);
    expect(BANDS.right).toEqual([62, 80]);
  });
  it("rotates opponent locations into the perspective frame", () => {
    expect(toPerspective(10, 5, 1, 1)).toEqual([10, 5]);
    expect(toPerspective(10, 5, 2, 1)).toEqual([110, 75]);
  });
  it("mirrors channels between teams and the mirror is an involution", () => {
    expect(channelFor("left", 2, 1)).toBe("right");
    expect(channelFor("left_half_space", 1, 1)).toBe("left_half_space");
    for (const c of Object.keys(MIRROR) as (keyof typeof MIRROR)[]) expect(MIRROR[MIRROR[c]]).toBe(c);
  });
  it("converts the height proxy back to pitch units", () => {
    expect(metresToX(105)).toBe(120);
    expect(metresToX(52.5)).toBe(60);
  });
  it("quantizes the overlay and picks a friendly legend maximum", () => {
    expect(seqStep(null, 0.2)).toBe(0);
    expect(seqStep(-0.04, 0.2)).toBe(0);
    expect(seqStep(0.2, 0.2)).toBe(5);
    expect(seqStep(0.1, 0.2)).toBe(3);
    expect(niceMax([0.01, 0.03])).toBe(0.1);
    expect(niceMax([0.17])).toBeCloseTo(0.2);
  });
});
