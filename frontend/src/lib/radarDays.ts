// Day grouping and staleness for the Radar feed. "Day" is the local calendar
// day an item arrived on Radar (created_at), not its publish date.
import type { RadarItem } from "./api";

/** Items on Radar this many days or longer, still unadded, are "stale" (one-click clear). */
export const STALE_DAYS = 5;

const DAY_MS = 24 * 60 * 60 * 1000;

export function isStale(item: RadarItem, now: Date = new Date()): boolean {
  return item.status === "new" && !item.added_source_id && now.getTime() - new Date(item.created_at).getTime() >= STALE_DAYS * DAY_MS;
}

/** Local YYYY-MM-DD, so groups follow the reader's own midnight. */
export function dayKey(iso: string): string {
  const d = new Date(iso);
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

export function dayLabel(key: string, now: Date = new Date()): string {
  const today = dayKey(now.toISOString());
  const yesterday = dayKey(new Date(now.getTime() - DAY_MS).toISOString());
  if (key === today) return "Today";
  if (key === yesterday) return "Yesterday";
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
