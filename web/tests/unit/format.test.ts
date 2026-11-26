import { describe, expect, it } from "vitest";
import { clock, displayMinute, fixed, matchDate, metres, ms, ppda, xt } from "../../src/lib/format";

describe("displayMinute", () => {
  it.each([
    [1, 0, "1'"], [1, 44, "45'"], [1, 45, "45+1'"], [1, 54, "45+10'"],
    [2, 45, "46'"], [2, 89, "90'"], [2, 93, "90+4'"],
  ])("period %i minute %i -> %s", (p, m, out) => expect(displayMinute(p, m)).toBe(out));
});

describe("units and precision", () => {
  it("formats xT to 3 dp and avoids -0.000", () => {
    expect(xt(0.12345)).toBe("0.123");
    expect(xt(-0.0000001)).toBe("0.000");
    expect(xt(null)).toBe("–");
  });
  it("formats metres, PPDA and latency", () => {
    expect(metres(41.1375)).toBe("41.1 m");
    expect(ppda(5.833333)).toBe("5.8");
    expect(ms(93.4)).toBe("93 ms");
    expect(fixed(Number.NaN, 2)).toBe("–");
  });
  it("formats the scrubber clock and dates", () => {
    expect(clock(3255.6)).toBe("54:15");
    expect(matchDate("2016-01-02")).toBe("Sat 2 Jan 2016");
  });
});
