import { describe, expect, it } from "vitest";
import {
  alertsAsOf, applyAlert, applyHistory, applyReset, applyTick, cooldownLeft, eventsAsOf, historyAsOf, initialState,
  marksAsOf, MAX_ALERTS, type MatchState,
} from "../../src/lib/state/reducers";
import { alert, minute, snapshot } from "./fixtures";

const NS = 2_000_000_000;

describe("tick", () => {
  it("replaces the snapshot, records receive latency and extends history by one window", () => {
    let s = applyTick(initialState(1), snapshot(600), NS);
    expect(s.snapshot?.match_second).toBe(600);
    expect(s.receiveLatencyMs.at(-1)).toBe(1000); // 2.0 s receipt - 1.0 s producer_ts
    expect(s.history.map((m) => m.window_end)).toEqual([600]);
    s = applyTick(s, snapshot(620), NS); // same boundary: no duplicate row
    expect(s.history).toHaveLength(1);
    s = applyTick(s, snapshot(661), NS);
    expect(s.history.map((m) => m.window_end)).toEqual([600, 660]);
  });

  it("records what bumped state_version", () => {
    let s = applyTick(initialState(1), snapshot(100, { version: 1 }), NS);
    expect(s.versionBump).toBeNull();
    s = applyTick(s, snapshot(130, { version: 2, reason: "goal" }), NS + 1);
    expect(s.versionBump).toMatchObject({ version: 2, reason: "goal" });
  });

  it("marks rebuilding while the replay is seeking", () => {
    const s = applyTick(initialState(1), snapshot(30, { status: "seeking" }), NS);
    expect(s.rebuilding).toBe(true);
  });
});

describe("alerts", () => {
  it("dedupes, orders by match second and caps the buffer", () => {
    let s: MatchState = applyTick(initialState(1), snapshot(5000), NS);
    s = applyAlert(applyAlert(s, alert(900)), alert(600));
    s = applyAlert(s, alert(900));
    expect(s.alerts.map((a) => a.alert.match_second)).toEqual([600, 900]);
    for (let i = 0; i < MAX_ALERTS + 10; i++) s = applyAlert(s, alert(1000 + i));
    expect(s.alerts).toHaveLength(MAX_ALERTS);
  });

  it("computes the remaining cooldown on the match clock", () => {
    const s = applyTick(initialState(1), snapshot(700), NS);
    expect(cooldownLeft(s, alert(600).alert)).toBe(200);
    expect(cooldownLeft(applyTick(s, snapshot(1000), NS), alert(600).alert)).toBe(0);
  });
});

describe("seek and reset", () => {
  it("a reset clears everything derived from hot state", () => {
    let s = applyTick(initialState(1), snapshot(1200), NS);
    s = applyAlert(s, alert(900));
    s = applyReset(s, 2);
    expect(s).toMatchObject({ epoch: 2, alerts: [], history: [], rebuilding: true });
  });

  it("a tick that moves the clock backwards truncates alerts and history", () => {
    let s = applyTick(initialState(1), snapshot(1200), NS);
    s = applyHistory(s, { match_id: 1, until: 1200, clamped: false, window_min: 5, minutes: [minute(600), minute(1200)],
      state_marks: [{ match_second: 300, state_version: 2, reason: "card" }, { match_second: 1100, state_version: 3, reason: "goal" }] });
    s = applyAlert(applyAlert(s, alert(700)), alert(1100));
    s = applyTick(s, snapshot(800, { end: 780 }), NS);
    expect(s.alerts.map((a) => a.alert.match_second)).toEqual([700]);
    expect(s.history.map((m) => m.window_end)).toEqual([600]);
    expect(s.marks.map((m) => m.match_second)).toEqual([300]);
  });
});

describe("UI leakage guard", () => {
  it("no selector returns anything after the current clock, whatever was received", () => {
    // simulate a server bug or race: data from minute 30 arrives while the clock is at minute 10
    let s = applyTick(initialState(1), snapshot(600), NS);
    s = { ...s, history: [minute(300), minute(1800)], marks: [{ match_second: 1700, state_version: 9, reason: "goal" }] };
    s = applyAlert(applyAlert(s, alert(500)), alert(1800));
    const t = s.snapshot!.match_second;
    expect(alertsAsOf(s).every((a) => a.alert.match_second <= t)).toBe(true);
    expect(alertsAsOf(s)).toHaveLength(1);
    expect(historyAsOf(s).every((m) => m.window_end <= t)).toBe(true);
    expect(marksAsOf(s)).toHaveLength(0);
    expect(eventsAsOf(s).every((e) => e.match_second <= t)).toBe(true);
    expect(eventsAsOf(s)).toHaveLength(1);
  });
});

describe("receive latency", () => {
  it("samples only when a new event arrives (not while paused)", () => {
    let s = applyTick(initialState(1), snapshot(600), NS);
    expect(s.receiveLatencyMs).toHaveLength(1);
    s = applyTick(s, snapshot(600, { status: "paused" }), NS + 5e9); // same last_event, 5 s later
    expect(s.receiveLatencyMs).toHaveLength(1);
  });
  it("ignores the stale last event of a paused replay on first load", () => {
    const s = applyTick(initialState(1), snapshot(600, { status: "paused" }), NS + 300e9);
    expect(s.receiveLatencyMs).toHaveLength(0);
  });
});
