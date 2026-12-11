// Day grouping and staleness for the Radar feed. "Day" is the local calendar
// day an item arrived on Radar (created_at), not its publish date.
import type { RadarItem } from "./api";

/** Items on Radar this many days or longer, still unadded, are "stale" (one-click clear). */
export const STALE_DAYS = 5;

/** Mirrors the backend's RADAR_ITEM_EXPIRY_DAYS: older items never reach the page. */
export const EXPIRY_DAYS = 14;

const DAY_MS = 24 * 60 * 60 * 1000;

/** Still on Radar and not added: counts as "new" and can be cleared. */
export function isPending(item: RadarItem): boolean {
  return item.status === "new" && !item.added_source_id;
}

export function isStale(item: RadarItem, now: Date = new Date()): boolean {
  return isPending(item) && now.getTime() - new Date(item.created_at).getTime() >= STALE_DAYS * DAY_MS;
}

/** Local YYYY-MM-DD, so groups follow the reader's own midnight. */
export function dayKey(when: string | Date): string {
  const d = typeof when === "string" ? new Date(when) : when;
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

/** The local calendar day `days` before `now` (calendar math, so DST-safe). */
function daysBefore(now: Date, days: number): Date {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() - days);
}

export function dayLabel(key: string, now: Date = new Date()): string {
  if (key === dayKey(now)) return "Today";
  if (key === dayKey(daysBefore(now, 1))) return "Yesterday";
  const [y, m, d] = key.split("-").map(Number);
  const date = new Date(y, m - 1, d);
  return date.toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    ...(y !== now.getFullYear() ? { year: "numeric" } : {}),
  });
}

export interface RadarDayGroup {
  key: string;
  items: RadarItem[];
}

/** Newest day first; items keep the order they came in (the page's sort). */
export function groupByDay(items: RadarItem[]): RadarDayGroup[] {
  const groups = new Map<string, RadarItem[]>();
  for (const item of items) {
    const key = dayKey(item.created_at);
    const list = groups.get(key);
    if (list) list.push(item);
    else groups.set(key, [item]);
  }
  return [...groups.entries()].sort(([a], [b]) => (a < b ? 1 : a > b ? -1 : 0)).map(([key, items]) => ({ key, items }));
}

/** Drop remembered open/closed days that have expired off Radar. */
export function pruneExpanded(map: Record<string, boolean>, now: Date = new Date()): Record<string, boolean> {
  const oldest = dayKey(daysBefore(now, EXPIRY_DAYS));
  return Object.fromEntries(Object.entries(map).filter(([key]) => key >= oldest));
}
