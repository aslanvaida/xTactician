# Frontend plan (M9, the showcase frontend)

This is the working copy of the M9 brief, updated after reading the M8 code. The API
contract is in [FRONTEND_API.md](FRONTEND_API.md) and the visual design in
[FRONTEND_DESIGN.md](FRONTEND_DESIGN.md). Milestones F0–F7 (and the F8 stretch) follow
the brief. Where M8 code and the brief disagree, the M8 code wins and the difference is
listed below.

## Goal

A second-screen tool for a match analyst that shows three things:

1. It is **live**: state updates within a fraction of a second, and alerts arrive on
   their own.
2. It is **honest**: every number traces back to a stored row, nothing comes from the
   future, and fakes, fallbacks and proxies are labelled.
3. It is **engineered**: freshness, traces, determinism, verifier outcomes and fault
   handling are visible.

## Hard rules

These are copied into `CLAUDE.md` under "Frontend".

1. **No future leakage.**
   - The picker shows the date, matchday and teams, never a score or result.
   - No view renders anything later than the replay position.
   - Every endpoint enforces this on the server.
2. **No invented data.**
   - Every number comes from an API response.
   - Empty states say what is missing.
3. **Label approximations.**
   - "Defensive action height (proxy)" and "Action-rate decay (proxy)".
   - A persistent "LLM: deterministic fake" badge, or the model name when a real model
     is used.
   - `degraded` answers are marked as a template fallback.
4. **Citations are clickable** and open the exact source row, with its verifier status.
5. **No crests, logos or kits.** Teams are text, with neutral Team A / Team B tokens.
6. **StatsBomb attribution** in the footer and the about panel.
7. **Training matches (weeks 1–19)** are disabled in the picker with the ADR-008 tooltip.
   `--allow-train` is never exposed.

## Changes from the brief (why)

| Brief | Plan | Why |
| --- | --- | --- |
| "Show the answer streaming in when SSE answers arrive" | A pending card appears immediately and fills in one step when the `answer` event (or the POST response) arrives. The elapsed time is shown while waiting. | Answers are one structured-output call that is verified **before** anything is shown (ADR-015). Streaming tokens would display unverified text and break invariant 3. |
| Browser receive latency from `producer_ts` | The consumer publishes per-batch freshness samples (`producer_ts`, `redis_write_ts`, match second) on the pub/sub channel `xtgen:{id}:freshness`. The API keeps them in memory, `tick` carries the latest `last_event`, and the browser computes `producer_ts → receipt`. | CLAUDE.md forbids wall-clock values in Redis keys, because snapshots must stay byte-identical. Pub/sub messages are not stored. The FRONTEND_API B11 draft put them in `xtctl:` keys; that is corrected here. |
| Fingerprint "identical across 20x and max-speed runs" in the UI | "Re-run to here" folds the same events up to the boundary through a fresh processor at max speed, in an isolated in-memory store, and compares SHA-256s with the live fingerprint at that boundary. The pytest test compares real 20x and max runs through Redpanda. | Re-running the live match at another speed would destroy the session's state. An isolated fold proves the same property (the same events give the same state regardless of pacing) in about 1 s. Seeking to a minute and then comparing is also offered. |
| SSE reconnect "on seek" | A new SSE `reset` event is forwarded from the consumer's reset. | M8 only signalled resets on the internal alert channel. |
| Recent events on the pitch | `tick` carries `recent_events` (the last 40, at or before the clock), read from the event log the API process already loads. The data is not stored in Redis. | The hot store holds metrics, not raw events. Reading events at or before the clock is point-in-time. |
| Replay status (idle, playing, paused, seeking, finished) | Added as `ReplayController.status`. | M8 kept only flags. |
| `display_minute` on the scoreboard | Computed in the snapshot from the period and the period-2 start in the state log (`data.clock.display_minute`). | Not in the M8 snapshot. |
| 50x speed | Added to the controls. | The controller accepts any speed. |
| Langfuse deep link | Included when `XT_LANGFUSE_*` is set. The v4 URL is `/project/{project_id}/traces/{trace_id}`. | v4 is what M8 deployed (ADR-016). |

## Milestones

- **F0**
  - The contract (committed alone).
  - This plan, `FRONTEND_DESIGN.md` and ADR-017.
  - The Vite, Svelte 5 and strict-TS scaffold in `web/`, built to `web/dist/` (committed)
    and served by FastAPI.
  - `make web` and `make web-types`.
- **F1**: the backend additions B1–B13 with pytest, the leakage tests and the chaos flag.
- **F2**: the shell, tokens, both themes, the lobby, the scoreboard and the replay
  controls (including seek).
- **F3**: the pitch (channels, threat overlay, height proxy, event marks) and the pressing
  and channel timelines.
- **F4**: the alert feed with evidence strips, the ask box, the evidence drawer, the
  squad and the summaries.
- **F5**: the scouting view.
- **F6**: "Under the hood": freshness, traces, the verifier log, the determinism check,
  chaos, the xT card and the pipeline map.
- **F7**: Playwright e2e, the screenshot loop, the README and the final `make demo`.
- **F8** (stretch): the full-time recap.
