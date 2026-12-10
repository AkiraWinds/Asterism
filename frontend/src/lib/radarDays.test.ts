import { test } from "node:test";
import assert from "node:assert/strict";
import type { RadarItem } from "./api";
import { dayKey, dayLabel, groupByDay, isStale, pruneExpanded } from "./radarDays.ts";

const now = new Date(2026, 11, 10, 12, 0);

function item(id: string, created: Date, extra: Partial<RadarItem> = {}): RadarItem {
  return {
    id, source_id: "s", url: `https://example.com/${id}`, title: id, summary: "", published_at: null,
    relevance_score: 0.5, quality_score: 0.5, reasoning: "", status: "new", added_source_id: null,
    created_at: created.toISOString(), ...extra,
  } as RadarItem;
}

test("groups newest day first and keeps the given order inside a day", () => {
  const groups = groupByDay([
    item("old", new Date(2026, 11, 7, 9)),
    item("todayB", new Date(2026, 11, 10, 8)),
    item("todayA", new Date(2026, 11, 10, 11)),
  ]);
  assert.deepEqual(groups.map((g) => g.key), ["2026-12-10", "2026-12-07"]);
  assert.deepEqual(groups[0].items.map((i) => i.id), ["todayB", "todayA"]);
});

test("labels today, yesterday, and other days with a year only when it differs", () => {
  assert.equal(dayLabel("2026-12-10", now), "Today");
  assert.equal(dayLabel("2026-12-09", now), "Yesterday");
  assert.equal(dayLabel("2026-12-07", now), "Mon, Dec 7");
  assert.match(dayLabel("2025-12-30", now), /2025/);
});

test("yesterday is the previous calendar day, even right after midnight on a DST change", () => {
  // 00:30 local on the day after a clock change: now - 24h could land two days back.
  const justAfterMidnight = new Date(2026, 2, 30, 0, 30);
  assert.equal(dayLabel(dayKey(new Date(2026, 2, 29, 12)), justAfterMidnight), "Yesterday");
});

test("an item is stale at 5 days on Radar, not before", () => {
  assert.equal(isStale(item("a", new Date(now.getTime() - 5 * 86400000)), now), true);
  assert.equal(isStale(item("b", new Date(now.getTime() - 4.9 * 86400000)), now), false);
});

test("an added item is never stale", () => {
  const old = new Date(now.getTime() - 9 * 86400000);
  assert.equal(isStale(item("a", old, { added_source_id: "src_1" }), now), false);
  assert.equal(isStale(item("b", old, { status: "added" }), now), false);
});

test("remembered days older than the 14-day expiry are dropped", () => {
  assert.deepEqual(pruneExpanded({ "2026-12-09": true, "2026-11-26": false, "2026-11-20": true }, now), {
    "2026-12-09": true,
    "2026-11-26": false,
  });
});
