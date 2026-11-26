/* eslint-disable svelte/prefer-svelte-reactivity -- URLSearchParams here are local parsers, not reactive state */
// Minimal hash router: #/ (lobby) and #/match/{id}?team={team_id}&tab={live|scouting|hood}.
export type Tab = "live" | "scouting" | "hood" | "recap";
export interface Route {
  view: "lobby" | "match";
  matchId?: number;
  team?: number;
  tab: Tab;
  trace?: string;
}

export function parse(hash: string): Route {
  const [path = "", query = ""] = hash.replace(/^#/, "").split("?");
  const params = new URLSearchParams(query);
  const m = /^\/match\/(\d+)/.exec(path);
  const tabParam = params.get("tab");
  const tab: Tab = tabParam === "scouting" || tabParam === "hood" || tabParam === "recap" ? tabParam : "live";
  if (!m || !m[1]) return { view: "lobby", tab };
  const team = params.get("team");
  return { view: "match", matchId: Number(m[1]), team: team ? Number(team) : undefined, tab, trace: params.get("trace") ?? undefined };
}

export function href(r: Partial<Route> & { view: Route["view"] }): string {
  if (r.view === "lobby") return "#/";
  const p = new URLSearchParams();
  if (r.team) p.set("team", String(r.team));
  if (r.tab && r.tab !== "live") p.set("tab", r.tab);
  if (r.trace) p.set("trace", r.trace);
  const qs = p.toString();
  return `#/match/${r.matchId}${qs ? `?${qs}` : ""}`;
}

class Router {
  route = $state<Route>(parse(typeof location === "undefined" ? "" : location.hash));
  constructor() {
    if (typeof window !== "undefined") {
      window.addEventListener("hashchange", () => (this.route = parse(location.hash)));
    }
  }
  go(r: Partial<Route> & { view: Route["view"] }) {
    location.hash = href(r);
  }
}

export const router = new Router();
