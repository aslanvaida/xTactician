// Cached as-of cold-store reads for the current match (as_of = the replayed match's date).
import { api } from "../api/client";
import type { ColdTeam } from "../api/types";

const teams = new Map<string, Promise<ColdTeam>>();

export function coldTeam(matchId: number, teamId: number, asOf: string): Promise<ColdTeam> {
  const key = `${matchId}:${teamId}:${asOf}`;
  let p = teams.get(key);
  if (!p) {
    p = api.coldTeam(matchId, teamId, asOf);
    p.catch(() => teams.delete(key));
    teams.set(key, p);
  }
  return p;
}
