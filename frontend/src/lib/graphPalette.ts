// Canvas can't read CSS variables, so the graph's colours live here as one
// small palette mirroring the paper/ink/indigo tokens in globals.css
// (light + the proposed dark values). Keep in sync when tokens change.
export const GRAPH_PALETTE = {
  light: { ink: "#1C1A17", muted: "#857D71", accent: "#2F2A7A", paper: "#F7F3EC" },
  dark: { ink: "#EDE7DA", muted: "#9C9384", accent: "#A9A3F0", paper: "#17150F" },
} as const;

export type GraphColors = (typeof GRAPH_PALETTE)["light"] | (typeof GRAPH_PALETTE)["dark"];

/** "#RRGGBB" + alpha 0–1 → rgba() */
export function withAlpha(hex: string, alpha: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

/** Node radius from degree: 3 + 1.6·√degree, clamped 3–16px (handoff 5.2). */
export function radiusFor(degree: number): number {
  return Math.min(16, Math.max(3, 3 + 1.6 * Math.sqrt(degree)));
}
