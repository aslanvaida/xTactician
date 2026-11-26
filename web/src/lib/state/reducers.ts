// Pure reducers and selectors for one match session. The store (match.svelte.ts) applies
// these in requestAnimationFrame batches. Selectors are the UI leakage guard: they never
// return anything later than the current clock (frontend rule 1), even if the server
// sent it.
import type { History, HistoryMinute, SSEAlert, SSEAnswer, Snapshot, StateMark } from "../api/types";

export type Connection = "connecting" | "open" | "reconnecting" | "closed";

export interface MatchState {
  matchId: number;
  snapshot: Snapshot | null;
  alerts: SSEAlert[];
  answers: SSEAnswer[];
  history: HistoryMinute[];
  marks: StateMark[];
  epoch: number;
  versionBump: { version: number; reason: string | null; at: number } | null;
  receiveLatencyMs: number[];
  connection: Connection;
  rebuilding: boolean;
}

export const MAX_ALERTS = 50;
export const MAX_ANSWERS = 30;
export const MAX_LATENCY_SAMPLES = 300;

export function initialState(matchId: number): MatchState {
  return {
    matchId, snapshot: null, alerts: [], answers: [], history: [], marks: [], epoch: 0,
    versionBump: null, receiveLatencyMs: [], connection: "connecting", rebuilding: false,
  };
}

export const clockOf = (s: MatchState): number => s.snapshot?.match_second ?? 0;

/** A tick replaces the snapshot. If the clock went backwards (seek), later rows are dropped. */
export function applyTick(s: MatchState, tick: Snapshot, receivedNs: number): MatchState {
  const prev = s.snapshot;
  const back = prev != null && tick.match_second < prev.match_second - 1e-6;
  let versionBump = s.versionBump;
  if (prev && tick.state_version !== prev.state_version) {
    versionBump = { version: tick.state_version, reason: tick.state_reason ?? null, at: receivedNs };
  }
  // sample only when a new event arrived: while paused, the same last_event keeps ageing
  // ... and only while playing: a paused or finished replay's last event is arbitrarily old
  const fresh =
    tick.last_event != null &&
    tick.replay?.status === "playing" &&
    tick.last_event.producer_ts_ns !== prev?.last_event?.producer_ts_ns;
  const lat = fresh
    ? [...s.receiveLatencyMs, (receivedNs - tick.last_event!.producer_ts_ns) / 1e6].slice(-MAX_LATENCY_SAMPLES)
    : s.receiveLatencyMs;
  const base: MatchState = {
    ...s,
    snapshot: tick,
    versionBump,
    receiveLatencyMs: lat,
    rebuilding: tick.replay?.status === "seeking",
  };
  if (!back) return extendHistory(base, tick);
  return truncateTo(base, tick.match_second);
}

/** Append the live w05 window to the history when the tick has a newer boundary. */
export function extendHistory(s: MatchState, tick: Snapshot): MatchState {
  const [a, b] = tick.teams;
  const wa = a?.windows["w05"];
  const wb = b?.windows["w05"];
  if (!a || !b || !wa || !wb || wa.window_id !== wb.window_id) return s;
  const last = s.history.at(-1);
  if (last && last.window_end >= wa.window_end) return s;
  const team = (w: typeof wa) => ({
    xt_gen_total: w.xt_gen_total, xt_conc_total: w.xt_conc_total,
    xt_gen_by_channel: w.xt_gen_by_channel, xt_conc_by_channel: w.xt_conc_by_channel,
    ppda: w.ppda, ppda_passes: w.ppda_passes, ppda_def_actions: w.ppda_def_actions,
    pressures_per_min: w.pressures_per_min, def_height_m_proxy: w.def_height_m_proxy, def_height_n: w.def_height_n,
  });
  const row: HistoryMinute = {
    minute: Math.ceil(wa.window_end / 60), window_id: wa.window_id, window_start: wa.window_start,
    window_end: wa.window_end, teams: { [String(a.team_id)]: team(wa), [String(b.team_id)]: team(wb) },
  };
  return { ...s, history: [...s.history, row] };
}

export function applyHistory(s: MatchState, h: History): MatchState {
  const clock = clockOf(s) || h.until;
  return {
    ...s,
    history: h.minutes.filter((m) => m.window_end <= clock),
    marks: h.state_marks.filter((m) => m.match_second <= clock),
  };
}

export function applyAlert(s: MatchState, p: SSEAlert): MatchState {
  if (s.alerts.some((a) => a.alert.id === p.alert.id)) return s;
  const alerts = [...s.alerts, p].sort((x, y) => x.alert.match_second - y.alert.match_second).slice(-MAX_ALERTS);
  return { ...s, alerts };
}

export function applyAnswer(s: MatchState, p: SSEAnswer): MatchState {
  const dup = s.answers.some((a) => a.record.trace_id && a.record.trace_id === p.record.trace_id);
  if (dup) return s;
  return { ...s, answers: [...s.answers, p].slice(-MAX_ANSWERS) };
}

/** Hot state was rebuilt from kick-off (start or seek): drop everything derived from it. */
export function applyReset(s: MatchState, epoch: number): MatchState {
  return { ...s, epoch, alerts: [], answers: [], history: [], marks: [], rebuilding: true, versionBump: null };
}

export function truncateTo(s: MatchState, clock: number): MatchState {
  return {
    ...s,
    alerts: s.alerts.filter((a) => a.alert.match_second <= clock),
    answers: s.answers.filter((a) => a.answer.as_of_minute * 60 <= clock + 60),
    history: s.history.filter((m) => m.window_end <= clock),
    marks: s.marks.filter((m) => m.match_second <= clock),
  };
}

// --- selectors (leakage guard) ---------------------------------------------------------------

export const alertsAsOf = (s: MatchState) => s.alerts.filter((a) => a.alert.match_second <= clockOf(s));
export const historyAsOf = (s: MatchState) => s.history.filter((m) => m.window_end <= clockOf(s));
export const marksAsOf = (s: MatchState) => s.marks.filter((m) => m.match_second <= clockOf(s));
export const eventsAsOf = (s: MatchState) => (s.snapshot?.recent_events ?? []).filter((e) => e.match_second <= clockOf(s));
export const answersAsOf = (s: MatchState) => s.answers.filter((a) => a.answer.as_of_minute * 60 <= clockOf(s) + 60);

/** Remaining cooldown (match-seconds) for an alert's channel, or 0. */
export function cooldownLeft(s: MatchState, alert: SSEAlert["alert"]): number {
  return Math.max(0, alert.cooldown_until - clockOf(s));
}
