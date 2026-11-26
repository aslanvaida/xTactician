// Minimal typed builders for reducer tests (shapes follow the generated OpenAPI types).
import type { HistoryMinute, SSEAlert, Snapshot, WindowView } from "../../src/lib/api/types";

export function windowView(end: number): WindowView {
  const ch = { left: 0.01, left_half_space: 0, centre: 0.02, right_half_space: 0, right: 0.03 };
  return {
    window_id: `w05-${String(end).padStart(5, "0")}`, window_start: end - 300, window_end: end,
    xt_gen_total: 0.1, xt_conc_total: 0.06, ppda: 7.5, ppda_passes: 15, ppda_def_actions: 2,
    pressures_per_min: 2.2, def_height_m_proxy: 40.1, def_height_n: 12,
    xt_conc_by_channel: ch, xt_gen_by_channel: ch, prog_by_channel: ch,
  };
}

export function snapshot(second: number, opts: { version?: number; reason?: string; status?: string; end?: number } = {}): Snapshot {
  const end = opts.end ?? Math.floor(second / 60) * 60;
  return {
    match_id: 1, title: "A v B", match_date: "2016-01-02", match_week: 20, match_second: second,
    minute: Math.floor(second / 60), display_minute: `${Math.floor(second / 60) + 1}'`, period: 1,
    state_version: opts.version ?? 1, state_reason: opts.reason ?? null,
    teams: [
      { team_id: 10, name: "A", side: "home", goals: 0, subs_remaining: 3, sent_off: 0, windows: end >= 60 ? { w05: windowView(end) } : {} },
      { team_id: 20, name: "B", side: "away", goals: 0, subs_remaining: 3, sent_off: 0, windows: end >= 60 ? { w05: windowView(end) } : {} },
    ],
    alerts: [],
    replay: { status: (opts.status ?? "playing") as "playing", speed: 20, position: second, epoch: 0, published: 0, duration: 5700 },
    llm: { mode: "fake" },
    server_ts_ns: 0,
    last_event: { index: 1, match_second: second, producer_ts_ns: 1_000_000_000, written_ts_ns: 1_050_000_000 },
    recent_events: [
      { index: 1, match_second: second - 10, minute: 0, type: "Pass", team_id: 10, player: "P", x: 50, y: 40 },
      { index: 2, match_second: second + 30, minute: 0, type: "Pass", team_id: 10, player: "Q", x: 60, y: 40 },
    ],
  };
}

export function alert(second: number, id = `a-${second}`): SSEAlert {
  return {
    type: "alert",
    alert: {
      id, match_id: 1, type: "FLANK_OVERLOAD_RISK", team_id: 20, channel: "left", match_second: second, state_version: 1,
      cooldown_until: second + 300,
      evidence: { metric: "xt_conc:left:10min", value: 0.2, baseline_mean: 0.02, baseline_sd: 0.03, baseline_n_segments: 100,
        baseline_n_matches: 12, z: 6, window_start: second - 600, window_end: second, source_row_ids: [] },
    },
    answer: { observation: "x", historical_precedent: null, recommended_adjustment: null, citations: [], as_of_minute: second / 60,
      state_version: 1, confidence: "low", insufficient_evidence: false, degraded: false, recommended_substitution: null },
    record: { kind: "alert", prompt_id: "p", context_tokens: 1, fact_refs: [], tool_calls: [], outcome: "verified",
      fallback_reason: null, total_ms: 1, attempts: [], trace_id: "t" },
  };
}

export function minute(end: number): HistoryMinute {
  const w = windowView(end);
  const t = { ...w } as unknown as HistoryMinute["teams"][string];
  return { minute: end / 60, window_id: w.window_id, window_start: w.window_start, window_end: end, teams: { "10": t, "20": t } };
}
