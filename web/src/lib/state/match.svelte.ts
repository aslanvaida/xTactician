// One live match session: a single EventSource with reconnect and backoff, a single
// matchState, and updates applied in requestAnimationFrame batches. Intermediate ticks
// within a frame are dropped rather than queued (docs/FRONTEND_PLAN.md section 8).
import { api } from "../api/client";
import type { SSEAlert, SSEAnswer, Snapshot } from "../api/types";
import {
  applyAlert, applyAnswer, applyHistory, applyReset, applyTick, initialState, type MatchState,
} from "./reducers";

type Msg =
  | { kind: "tick"; data: Snapshot; at: number }
  | { kind: "alert"; data: SSEAlert }
  | { kind: "answer"; data: SSEAnswer }
  | { kind: "reset"; epoch: number };

const nowNs = () => (performance.timeOrigin + performance.now()) * 1e6;

export class MatchStore {
  state = $state<MatchState>(initialState(0));
  private es: EventSource | null = null;
  private queue: Msg[] = [];
  private raf = 0;
  private backoff = 500;
  private closed = false;
  private historyTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(public readonly matchId: number) {
    this.state = initialState(matchId);
  }

  async start(): Promise<void> {
    await this.refetch();
    this.connect();
  }

  /** Snapshot + history up to the current position (after connect, reconnect or seek). */
  async refetch(): Promise<void> {
    try {
      const snap = await api.snapshot(this.matchId);
      let s = applyTick(this.state, snap, nowNs());
      for (const a of snap.alerts) s = applyAlert(s, a);
      const h = await api.history(this.matchId, snap.match_second);
      this.state = applyHistory(s, h);
    } catch {
      /* the next tick or reconnect retries */
    }
  }

  private scheduleHistory(delay = 400): void {
    if (this.historyTimer) clearTimeout(this.historyTimer);
    this.historyTimer = setTimeout(async () => {
      try {
        const h = await api.history(this.matchId, this.state.snapshot?.match_second);
        this.state = applyHistory(this.state, h);
      } catch {
        /* retried on the next gap */
      }
    }, delay);
  }

  private connect(): void {
    if (this.closed) return;
    this.state = { ...this.state, connection: this.es ? "reconnecting" : "connecting" };
    const es = new EventSource(`/api/matches/${this.matchId}/events`);
    this.es = es;
    es.onopen = () => {
      this.backoff = 500;
      this.state = { ...this.state, connection: "open" };
    };
    es.onerror = () => {
      es.close();
      if (this.closed) return;
      this.state = { ...this.state, connection: "reconnecting" };
      setTimeout(() => {
        void this.refetch().then(() => this.connect());
      }, this.backoff);
      this.backoff = Math.min(this.backoff * 2, 8000);
    };
    es.addEventListener("tick", (e) => this.enqueue({ kind: "tick", data: JSON.parse((e as MessageEvent).data), at: nowNs() }));
    es.addEventListener("alert", (e) => this.enqueue({ kind: "alert", data: JSON.parse((e as MessageEvent).data) }));
    es.addEventListener("answer", (e) => this.enqueue({ kind: "answer", data: JSON.parse((e as MessageEvent).data) }));
    es.addEventListener("reset", (e) => this.enqueue({ kind: "reset", epoch: JSON.parse((e as MessageEvent).data).epoch }));
  }

  private enqueue(m: Msg): void {
    this.queue.push(m);
    if (!this.raf) this.raf = requestAnimationFrame(() => this.flush());
  }

  private flush(): void {
    this.raf = 0;
    const batch = this.queue;
    this.queue = [];
    const lastTick = [...batch].reverse().find((m) => m.kind === "tick");
    let s = this.state;
    let needHistory = false;
    for (const m of batch) {
      if (m.kind === "tick") {
        if (m !== lastTick) continue; // drop intermediate frames
        const wasRebuilding = s.rebuilding;
        const prevEnd = s.history.at(-1)?.window_end ?? 0;
        s = applyTick(s, m.data, m.at);
        const end = m.data.teams[0]?.windows["w05"]?.window_end ?? 0;
        if ((wasRebuilding && !s.rebuilding) || end - prevEnd > 61 || m.data.match_second < prevEnd) needHistory = true;
      } else if (m.kind === "alert") s = applyAlert(s, m.data);
      else if (m.kind === "answer") s = applyAnswer(s, m.data);
      else s = applyReset(s, m.epoch);
    }
    this.state = s;
    if (needHistory) this.scheduleHistory();
  }

  /** Submit a question; the answer arrives both as the POST response and as an SSE event. */
  async ask(question: string, teamId?: number): Promise<SSEAnswer> {
    const a = await api.ask(this.matchId, question, teamId);
    this.state = applyAnswer(this.state, a);
    return a;
  }

  close(): void {
    this.closed = true;
    this.es?.close();
    if (this.raf) cancelAnimationFrame(this.raf);
    if (this.historyTimer) clearTimeout(this.historyTimer);
    this.state = { ...this.state, connection: "closed" };
  }
}
