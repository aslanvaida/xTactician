// Typed API client. Every number the UI shows comes through here (frontend rule 2).
import type * as T from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function req<R>(path: string, init?: RequestInit): Promise<R> {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  if (!r.ok) {
    let detail = r.statusText;
    try {
      const b = (await r.json()) as { detail?: unknown };
      if (typeof b.detail === "string") detail = b.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(r.status, detail);
  }
  return (await r.json()) as R;
}

const post = <R>(path: string, body: unknown) => req<R>(path, { method: "POST", body: JSON.stringify(body) });
const m = (id: number) => `/api/matches/${id}`;
const q = (o: Record<string, string | number | undefined | null>) =>
  new URLSearchParams(Object.entries(o).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)])).toString();

export const api = {
  matches: () => req<T.MatchListItem[]>("/api/matches"),
  session: () => req<T.SessionOut>("/api/session"),
  startSession: (id: number, speed: number | null, paused = false) =>
    post<T.SessionOut>(`${m(id)}/session`, { speed, paused }),
  snapshot: (id: number) => req<T.Snapshot>(`${m(id)}/snapshot`),
  history: (id: number, until?: number) => req<T.History>(`${m(id)}/history?${q({ until })}`),
  squad: (id: number) => req<T.Squad>(`${m(id)}/squad`),
  summaries: (id: number) => req<T.SummaryOut[]>(`${m(id)}/summaries`),
  control: (id: number, action: "pause" | "resume" | "speed" | "seek", value?: number | null) =>
    post<T.ControlResult>(`${m(id)}/control`, { action, value: value ?? null }),
  ask: (id: number, question: string, teamId?: number) =>
    post<T.SSEAnswer>(`${m(id)}/ask`, { question, team_id: teamId ?? null }),
  coldTeam: (id: number, teamId: number, asOf: string) =>
    req<T.ColdTeam>(`/api/cold/team/${teamId}?${q({ match_id: id, as_of: asOf })}`),
  coldPlayer: (id: number, playerId: number, asOf: string) =>
    req<T.ColdPlayer>(`/api/cold/player/${playerId}?${q({ match_id: id, as_of: asOf })}`),
  coldSearch: (id: number, query: string, asOf: string, teamId?: number) =>
    req<T.ColdSearch>(`/api/cold/search?${q({ match_id: id, q: query, as_of: asOf, team_id: teamId, k: 6 })}`),
  evidence: (id: number, citationId: string) =>
    req<T.EvidenceOut>(`/api/evidence/${encodeURIComponent(citationId)}?${q({ match_id: id })}`),
  trace: (traceId: string) => req<T.TraceOut>(`/api/traces/${traceId}`),
  xtGrid: () => req<T.XTGridOut>("/api/xt/grid"),
  metrics: (id: number) => req<T.SystemMetrics>(`/api/system/metrics?${q({ match_id: id })}`),
  recap: (id: number) => req<T.Recap>(`${m(id)}/recap`),
  fingerprint: (id: number) => req<T.Fingerprint>(`${m(id)}/fingerprint`),
  recompute: (id: number, at: number) => post<T.Fingerprint>(`${m(id)}/fingerprint/recompute`, { at }),
  chaos: (mode: T.ChaosMode) => post<{ mode: T.ChaosMode }>("/api/dev/chaos/llm", { mode }),
};
