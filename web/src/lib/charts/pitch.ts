// Pitch geometry shared by the pitch and its tests (mirrors data/pitch.py).
import { CHANNELS, type Channel } from "../api/types";

export const PITCH = { length: 120, width: 80, metres: 105 } as const;
/** Lane boundaries on y in a team's own frame (penalty area 18/62, six-yard box 30/50). */
export const BANDS: Record<Channel, [number, number]> = {
  left: [0, 18],
  left_half_space: [18, 30],
  centre: [30, 50],
  right_half_space: [50, 62],
  right: [62, 80],
};
export const MIRROR: Record<Channel, Channel> = {
  left: "right", left_half_space: "right_half_space", centre: "centre", right_half_space: "left_half_space", right: "left",
};

/** Express a location from `actingTeam`'s frame in `perspective`'s frame (180° rotation if they differ). */
export function toPerspective(x: number, y: number, actingTeam: number, perspective: number): [number, number] {
  return actingTeam === perspective ? [x, y] : [PITCH.length - x, PITCH.width - y];
}

/** Channel as seen from `perspective`, given a channel in `team`'s own frame. */
export function channelFor(channel: Channel, team: number, perspective: number): Channel {
  return team === perspective ? channel : MIRROR[channel];
}

/** Metres from own goal (proxy, 105 m pitch) back to pitch x units. */
export const metresToX = (m: number) => (m * PITCH.length) / PITCH.metres;

/** Quantize a value into one of the six sequential ramp steps. */
export function seqStep(v: number | null | undefined, max: number): number {
  if (v == null || !(max > 0)) return 0;
  return Math.max(0, Math.min(5, Math.floor((Math.max(0, v) / max) * 6)));
}

/** A friendly upper bound for the legend (multiples of 0.05 xT, at least 0.1). */
export function niceMax(values: (number | null | undefined)[], floor = 0.1, step = 0.05): number {
  const m = Math.max(floor, ...values.map((v) => (v == null ? 0 : v)));
  return Math.ceil(m / step - 1e-9) * step;
}

export { CHANNELS };
