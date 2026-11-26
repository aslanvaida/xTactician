# Frontend API contract (M9)

This is written from the M8 code (`src/xtactician/api/app.py`, `api/live.py`,
`generation/alert_worker.py`, `generation/orchestrator.py`, `stream/consumer.py`). Part A
is what exists today. Part B lists the changes and additions F1 makes. Where M8 code and
the M9 brief disagree, the M8 behaviour is described here and the change is listed in
Part B. Every response and SSE payload becomes a Pydantic model in the OpenAPI schema
(Part C), so the TypeScript types are generated from them.

Conventions:

- `match_second` is the canonical elapsed match clock (ADR-001).
- "minute" means `int(match_second // 60)` unless a field says `display_minute`.
- Times are match-clock unless a field ends in `_ns` (wall-clock nanoseconds, used only
  for latency).

## A. Existing endpoints (M8)

| Method | Path | Params | Response |
| --- | --- | --- | --- |
| GET | `/api/health` | | `{status: "ok"}` |
| GET | `/api/metrics` | | `{alerts_delivered, delivery_p50_ms, delivery_p95_ms, answer_outcomes: {outcome: count}}` (replaced by `/api/system/metrics`, see B7) |
| GET | `/api/matches/{match_id}/snapshot` | | `Snapshot` (below) |
| POST | `/api/matches/{match_id}/ask` | body `{question: str, team_id?: int}` | `AnswerEvent` (below). 409 if the match has no hot state, 422 if `team_id` is not in the match, 404 for an unknown match |
| POST | `/api/matches/{match_id}/control` | body `{action: "pause" \| "resume" \| "speed" \| "seek", value?: float}` (seek value is in **match minutes**, speed `0` means max) | `{ok, action}`. 409 if no replay controller is registered in this process |
| GET | `/api/matches/{match_id}/events` | | SSE stream (below) |
| GET | `/` | | dashboard (static files) |

### `Snapshot` (M8 shape)

```
match_id, title, match_date, match_second, minute, period, state_version,
teams: [{team_id, name, goals?, subs_remaining?, sent_off?,
         windows: {w05|w15: {window_id, xt_gen_total, xt_conc_total, ppda,
                             pressures_per_min, def_height_m_proxy,
                             xt_conc_by_channel: {left, left_half_space, centre, right_half_space, right}}}}],
alerts: [AlertEvent]  (explained alerts, last 20; [] inside ticks),
replay?: {position, epoch, published}
```

All values come from the hot store as of the current clock (`HotReader`, point-in-time).

### SSE `/api/matches/{id}/events` (M8)

| event | data | when |
| --- | --- | --- |
| `tick` | `Snapshot` with `alerts: []` | every 1 s (wall clock) |
| `alert` | `AlertEvent = {type: "alert", alert: Alert, answer: TacticalAnswer, record: GenerationRecord}` | the alert worker has explained a newly fired alert |
| `answer` | `AnswerEvent = {type: "answer", question, answer: TacticalAnswer, record: GenerationRecord}` | any `/ask` in this process |

- `Alert` (`detectors/base.py`) has these fields: `id`, `match_id`, `type`, `team_id`,
  `channel`, `match_second`, `state_version`, `cooldown_until`, and `evidence`.
  `evidence` holds `metric`, `value`, `baseline_mean`, `baseline_sd`,
  `baseline_n_segments`, `baseline_n_matches`, `z`, `window_start`, `window_end` and
  `source_row_ids`.
- `TacticalAnswer` (`generation/schema.py`) has `observation`, `historical_precedent`,
  `recommended_adjustment`, `recommended_substitution`, `citations`, `as_of_minute`,
  `state_version`, `confidence`, `insufficient_evidence` and `degraded`. Each entry in
  `citations` is `{source, id, match_id, match_minute, match_date}`.
- `GenerationRecord` (`alert_worker.record_json`) has `kind`, `prompt_id`,
  `context_tokens`, `fact_refs`, `tool_calls`, `outcome`, `fallback_reason`, `total_ms`
  and `attempts`. Each entry in `attempts` is
  `{kind, model, input_tokens, output_tokens, latency_ms, error, verified, problems}`.
  `outcome` is one of `verified`, `repaired`, `fallback` or `insufficient`.

**Not streamed token by token.** An answer is one structured-output response (ADR-015),
so it arrives whole. "Streaming in" in the UI means the pending card appears at once and
fills when the `answer` event arrives.

### Replay controller (M8)

`ReplayController` holds a few flags: `paused`, `stopped`, a pending `seek_to`, and
`epoch`, which increments on every seek. Each reset publishes a `reset` control message.
The consumer then wipes hot state and publishes `{"reset": epoch}` on the internal alert
channel. That reset is **not** forwarded to SSE in M8 (B10 adds it).

## B. Changes and additions in F1

All of these are read-only with respect to the hot store, which is written only by the
consumer. Every time-dependent endpoint clamps to the current replay position on the
server and has a leakage test.

| # | Method | Path | Params | Response model |
| --- | --- | --- | --- | --- |
| B1 | GET | `/api/matches` | | `MatchListItem[]`: `match_id, match_date, match_week, home_team{id,name}, away_team{id,name}, split, selectable, disabled_reason?`. **No score or result keys.** |
| B2 | GET | `/api/matches/{id}/history` | `until` (match_second, optional) | `History`: `{match_id, until, minutes: [{minute, match_second_end, teams: {team_id: TeamMinute}}], state_marks: [{match_second, state_version, reason}]}`. `TeamMinute` holds xt_gen/xt_conc per channel and in total, ppda with its passes and defensive actions, pressures_per_min and def_height_m_proxy with its n (5-minute window ending at each minute). Computed by the pure engine over events with `match_second < until`. `until` is clamped to the current position. |
| B3 | GET | `/api/cold/team/{team_id}` | `as_of` (date, **required**), `match_id` | `ColdTeam`: season to date, recent matches, per-channel `ChannelBaseline` (the detector's own), plus `as_of` and `boundary_note`. `as_of` is clamped to the replayed match's date. |
| B3 | GET | `/api/cold/player/{player_id}` | `as_of` (required), `match_id` | `PlayerSeasonToDate`, clamped as above |
| B3 | GET | `/api/cold/search` | `q`, `as_of` (required), `match_id`, `team_id?`, `k?` | `NarrativeHit[]` with `similarity = 1 − cosine distance` |
| B4 | GET | `/api/evidence/{citation_id}` | `match_id` | `Evidence`: `{id, store: hot\|cold, kind, keys, value?, label, window?{start,end,size_min}, match?{match_id,date}, as_of, available: bool, note?}`. Resolves metric rows, summaries, alerts, state facts, `tms:`, `sub:`, `std:`, `subs:`, `narr:` and `card:`. Hot rows that would lie after the current position return `available: false`. |
| B5 | GET | `/api/traces/{trace_id}` | | `Trace`: `{trace_id, spans: [{span_id, parent_id, name, start_ns, duration_ms, attributes}], langfuse_url?}` from the JSONL exporter |
| B5 | GET | `/api/matches/{id}/alerts/{alert_id}/trace` | | `{trace_id}`. The worker stores the trace id with each explanation. |
| B6 | GET | `/api/xt/grid` | | `XTGridInfo`: `{model_version, content_hash, n_x, n_y, grid, training_match_weeks: [min,max], n_training_matches}` |
| B7 | GET | `/api/system/metrics` | `match_id?` | `SystemMetrics`: `{freshness: {p50_ms, p95_ms, n, histogram}, events_per_sec, delivery: {p50_ms, p95_ms, n}, verifier: {verified, repaired, fallback, insufficient}, recent_outcomes[], dlq, cache: "not built yet (Phase 2)", llm: {mode: fake\|anthropic, model}, chaos_enabled}` |
| B8 | GET | `/api/matches/{id}/fingerprint` | `at` (match_second, optional; default is the latest boundary) | `Fingerprint`: `{match_id, at_boundary, sha256, n_windows, source: live\|replay}`. A canonical SHA-256 over the hot-store contents restricted to windows ending at or before the boundary. B8b recomputes it from a fresh in-process fold. |
| B8b | POST | `/api/matches/{id}/fingerprint/recompute` | body `{at, mode: "max-speed-fold"}` | `Fingerprint` computed by replaying events up to `at` through a fresh processor into an isolated in-memory store, for side-by-side comparison |
| B9 | POST | `/api/dev/chaos/llm` | body `{mode: "429" \| "504" \| "timeout" \| "off"}` | `{mode}`. Enabled only when `XT_DEV_CHAOS=1`, otherwise **404**. The next LLM call fails in that mode. |
| B10 | SSE | `reset` event | `{epoch, at_match_second}` | sent when hot state is rebuilt (start or seek) |
| B11 | SSE | `tick` additions | `display_minute`, `replay.status`, `replay.speed`, `last_event: {index, match_second, producer_ts_ns, written_ts_ns}`, `server_ts_ns`, `recent_events[]` | `last_event` comes from a control key outside hot state (`xtctl:{id}:last_event`), so snapshots stay deterministic. `recent_events` are the last 40 events at or before the clock, with type, team, player, location and minute. |
| B12 | GET | `/api/matches/{id}/squad` | | `Squad`: players on the pitch, bench, used and sent off, with names, cards, minutes played and fatigue ratio, as of the current clock |
| B13 | GET | `/api/matches/{id}/summaries` | | the window summaries recorded so far |

### Replay state machine (B11)

```
           start                   pause
 idle ───────────────► playing ◄──────────► paused
                         │  ▲  resume
                    seek │  │ rebuild done
                         ▼  │
                       seeking ──── (events < target republished at max speed)
                         │
           last event    ▼
 playing ───────────► finished      (seek from finished → seeking)
```

`replay.status` is one of `idle`, `playing`, `paused`, `seeking` or `finished`. It
comes from the controller (`ReplayController.status`).

## C. Typing

- Every response above, plus `SSETick`, `SSEAlert`, `SSEAnswer` and `SSEReset`, is a
  Pydantic model in `src/xtactician/api/models.py`.
- The SSE models are added to `components.schemas` through a custom `app.openapi()`
  (documented in that module).
- `make web-types` exports the schema and runs `openapi-typescript` into
  `web/src/lib/api/schema.d.ts`. `make test-web` fails if the generated file differs
  from the committed one.

## D. Amendments after F1 (as built)

- **`POST /control` seek value is now match seconds** (it was minutes in M8). The UI
  scrubber works in match seconds. `ControlResult` also returns `status`.
- **B5:** the per-alert trace endpoint was not needed. The worker and `/ask` store
  `record.trace_id` with every answer, and `GET /api/traces/{trace_id}` reads it.
  Prompt inputs (`langfuse.observation.input`) are stripped from trace responses.
- **B11:** `last_event` comes from the consumer's per-batch pub/sub message on
  `xtgen:{id}:freshness`, held in API memory by `FreshnessMonitor`. Nothing is written
  to Redis keys (CLAUDE.md frontend rule 8). `replay.speed` is `null` for max.
  `replay.duration` is the match length.
- **B8:** fingerprints are defined at the **newest window boundary** only. Eviction
  keeps exactly the windows ending in `[newest − 900, newest]`, so older boundaries
  can't be compared from live state. `POST /fingerprint/recompute {at}` uses a fresh
  in-process fold and compares at that same boundary. The canonical content is: those
  windows' rows, alerts ≤ B, summaries ending ≤ B, and state-log entries < B.
- **B12** `/squad` and **B13** `/summaries` exist as planned. `/api/metrics` (M8) was
  replaced by `/api/system/metrics?match_id=`.
- `/api/evidence/{id}?match_id=` resolves hot rows through the in-process fold up to the
  clock, so rows already evicted from Redis still resolve, and rows after the clock
  return `available: false`. Cold ids (`tms:`, `sub:`, `card:`, `narr:`, `std:`,
  `subs:`) resolve with `as_of` set to the replayed match's date.

## E. F8 addition

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/matches/{id}/recap` | `Recap`: `{match_id, available, note, weak_label_note, until, match_end, items: [RecapItem], summary?}`. `available` is false until the replay clock reaches the last event. Only events ≤ the clock are used. `RecapItem = {alert, window_end, follow: [RecapEvent], shot_in_channel, goal_conceded, sub_by_team, shift_by_team, base_rate_shot_in_channel}`. `RecapEvent = {match_second, display_minute, kind: shot\|goal\|substitution\|tactical_shift, team_id, team_name, player?, channel? (alerted team's frame), in_alert_channel, detail}` |
