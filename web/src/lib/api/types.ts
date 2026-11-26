// Named aliases for the generated OpenAPI models (make web-types).
import type { components } from "./schema";

type S = components["schemas"];
export type MatchListItem = S["MatchListItem"];
export type Snapshot = S["Snapshot"];
export type SSETick = S["SSETick"];
export type SSEAlert = S["SSEAlert"];
export type SSEAnswer = S["SSEAnswer"];
export type SSEReset = S["SSEReset"];
export type TeamView = S["TeamView"];
export type WindowView = S["WindowView"];
export type ReplayView = S["ReplayView"];
export type RecentEvent = S["RecentEvent"];
export type History = S["History"];
export type HistoryMinute = S["HistoryMinute"];
export type HistoryTeamMinute = S["HistoryTeamMinute"];
export type StateMark = S["StateMark"];
export type Squad = S["Squad"];
export type SquadTeam = S["SquadTeam"];
export type SquadPlayer = S["SquadPlayer"];
export type SummaryOut = S["SummaryOut"];
export type TacticalAnswer = S["TacticalAnswer"];
export type Citation = S["Citation"];
export type Alert = S["Alert"];
export type GenerationRecord = S["GenerationRecordOut"];
export type EvidenceOut = S["EvidenceOut"];
export type ColdTeam = S["ColdTeam"];
export type ColdPlayer = S["ColdPlayer"];
export type ColdSearch = S["ColdSearch"];
export type ChannelBaseline = S["ChannelBaseline"];
export type TraceOut = S["TraceOut"];
export type SpanOut = S["SpanOut"];
export type XTGridOut = S["XTGridOut"];
export type SystemMetrics = S["SystemMetrics"];
export type Fingerprint = S["Fingerprint"];
export type SessionOut = S["SessionOut"];
export type ControlResult = S["ControlResult"];
export type ChaosMode = S["ChaosRequest"]["mode"];
export type Recap = S["Recap"];
export type RecapItem = S["RecapItem"];
export type RecapEvent = S["RecapEvent"];
export type RecapSummary = S["RecapSummary"];

export const CHANNELS = ["left", "left_half_space", "centre", "right_half_space", "right"] as const;
export type Channel = (typeof CHANNELS)[number];
export const CHANNEL_LABEL: Record<Channel, string> = {
  left: "left",
  left_half_space: "left half-space",
  centre: "centre",
  right_half_space: "right half-space",
  right: "right",
};
