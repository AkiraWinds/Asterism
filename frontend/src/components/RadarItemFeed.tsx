"use client";

// Shortlisted radar items as hairline-separated rows (handoff 5.3). `items` and
// its setter live in the page (a refresh overwrites the list wholesale), so this
// component reports mutations up. Per-item pending/error/added state is local.
// Added items stay in place showing "✓ Added to library · Open →" instead of
// vanishing, so the reader can jump straight to the new source.
// Items are grouped by the day they arrived: the newest day starts open, older
// days start folded, and the reader's open/closed choices persist per day.
import { Dispatch, SetStateAction, useEffect, useState } from "react";
import Link from "next/link";
import { addRadarItem, dismissRadarItem, FeedSource, RadarItem } from "@/lib/api";
import { TextAction } from "./ui";
import { relativeTime } from "@/lib/relativeTime";
import { dayLabel, groupByDay, isStale, STALE_DAYS } from "@/lib/radarDays";

const EXPANDED_KEY = "asterism-radar-expanded-days";

function readExpanded(): Record<string, boolean> {
  try {
    const raw = window.localStorage.getItem(EXPANDED_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function writeExpanded(value: Record<string, boolean>) {
  try {
    window.localStorage.setItem(EXPANDED_KEY, JSON.stringify(value));
  } catch {
    // Storage full or blocked: the choice just won't survive a reload.
  }
}

interface RadarItemFeedProps {
  items: RadarItem[];
  sources: FeedSource[];
  onItemsChange: Dispatch<SetStateAction<RadarItem[]>>;
}

/** Scores arrive as 0–1 floats; show them as whole numbers out of 100. */
function score(n: number): number {
  return Math.round((n <= 1 ? n * 100 : n));
}

export function RadarItemFeed({ items, sources, onItemsChange }: RadarItemFeedProps) {
  const [pendingAction, setPendingAction] = useState<{ id: string; action: "add" | "dismiss" } | null>(null);
  const [itemError, setItemError] = useState<{ id: string; message: string } | null>(null);
  const [added, setAdded] = useState<Record<string, string>>({});
  // Only the reader's explicit toggles; untouched days fall back to "newest open".
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  // Read after mount so the server render (no localStorage) matches the first client render.
  useEffect(() => setExpanded(readExpanded()), []);

  function toggleDay(key: string, open: boolean) {
    setExpanded((prev) => {
      const next = { ...prev, [key]: !open };
      writeExpanded(next);
      return next;
    });
  }

  const sourceName = (id: string) => sources.find((s) => s.id === id)?.name;

  async function handleAdd(item: RadarItem) {
    setPendingAction({ id: item.id, action: "add" });
    setItemError(null);
    try {
      const result = await addRadarItem(item.id);
      setAdded((prev) => ({ ...prev, [item.id]: result.id }));
      // Mirror the new state up so the page's "Clear old" count skips it.
      onItemsChange((prev) =>
        prev.map((i) => (i.id === item.id ? { ...i, status: "added", added_source_id: result.id } : i)),
      );
    } catch (err) {
      setItemError({ id: item.id, message: err instanceof Error ? err.message : "Failed to add item" });
    } finally {
      setPendingAction(null);
    }
  }

  async function handleDismiss(item: RadarItem) {
    setPendingAction({ id: item.id, action: "dismiss" });
    setItemError(null);
    try {
      await dismissRadarItem(item.id);
      onItemsChange((prev) => prev.filter((i) => i.id !== item.id));
    } catch (err) {
      setItemError({ id: item.id, message: err instanceof Error ? err.message : "Failed to dismiss item" });
    } finally {
      setPendingAction(null);
    }
  }

  const groups = groupByDay(items);

  function renderItem(item: RadarItem) {
        const addedId = added[item.id] ?? item.added_source_id;
        const pending = pendingAction?.id === item.id;
        const stale = isStale(item);
        const meta = [sourceName(item.source_id), relativeTime(item.published_at ?? item.created_at)]
          .filter(Boolean)
          .join(" · ");
        const body = item.summary || item.reasoning;
        return (
          <li key={item.id} className="py-6">
            {(meta || stale) && (
              <p className="flex items-baseline gap-2 text-[0.75rem] text-muted-foreground">
                {meta}
                {stale && (
                  <span
                    className="sc rounded-full border border-border px-1.5 text-[0.625rem]"
                    title={`On Radar for ${STALE_DAYS}+ days`}
                  >
                    {STALE_DAYS}d+
                  </span>
                )}
              </p>
            )}
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="mt-1.5 block font-serif text-[1.25rem] leading-[1.3] text-foreground transition-colors duration-150 hover:text-accent"
            >
              {item.title}
            </a>
            {body && (
              <p className="mt-2 line-clamp-2 text-[0.90625rem] leading-[1.55] text-foreground/85">{body}</p>
            )}
            <div className="mt-3 flex flex-wrap items-baseline gap-x-6 gap-y-2">
              <span className="flex items-baseline gap-4 text-[0.8125rem]">
                <span>
                  <span className="sc text-[0.6875rem] text-muted-foreground">relevance</span>{" "}
                  <span className="font-medium tabular-nums text-foreground">{score(item.relevance_score)}</span>
                </span>
                <span>
                  <span className="sc text-[0.6875rem] text-muted-foreground">quality</span>{" "}
                  <span className="font-medium tabular-nums text-foreground">{score(item.quality_score)}</span>
                </span>
              </span>
              <span className="flex-1" />
              {addedId ? (
                <span className="flex items-baseline gap-4 text-[0.8125rem]">
                  <span className="text-accent">✓ Added to library</span>
                  <Link
                    href={`/?source=${encodeURIComponent(addedId)}`}
                    className="font-medium text-foreground hover:text-accent"
                  >
                    Open →
                  </Link>
                </span>
              ) : (
                <span className="flex items-baseline gap-4">
                  <TextAction onClick={() => handleAdd(item)} disabled={pending}>
                    {pending && pendingAction?.action === "add" ? "Adding…" : "Add to library"}
                  </TextAction>
                  <TextAction muted onClick={() => handleDismiss(item)} disabled={pending}>
                    {pending && pendingAction?.action === "dismiss" ? "Dismissing…" : "Dismiss"}
                  </TextAction>
                </span>
              )}
            </div>
            {itemError?.id === item.id && (
              <p className="mt-2 text-[0.8125rem] text-destructive/80">{itemError.message}</p>
            )}
          </li>
        );
  }

  return (
    <div>
      {groups.map((group, index) => {
        const open = expanded[group.key] ?? index === 0;
        const staleCount = group.items.filter((i) => isStale(i)).length;
        const label = dayLabel(group.key);
        const count = label === "Today" ? `${group.items.length} new` : String(group.items.length);
        return (
          <section key={group.key} className="border-b border-border last:border-b-0">
            <button
              type="button"
              aria-expanded={open}
              onClick={() => toggleDay(group.key, open)}
              className="flex w-full items-baseline gap-2 py-4 text-left text-muted-foreground transition-colors duration-150 hover:text-foreground"
            >
              <span aria-hidden className={`inline-block w-3 text-[0.6875rem] transition-transform duration-150 ${open ? "rotate-90" : ""}`}>
                ▸
              </span>
              <span className="sc text-[0.75rem]">
                {label} · {count}
              </span>
              <span className="flex-1" />
              {staleCount > 0 && (
                <span className="sc text-[0.6875rem]">
                  {staleCount === group.items.length ? `${STALE_DAYS}d+` : `${staleCount} × ${STALE_DAYS}d+`}
                </span>
              )}
            </button>
            {open && <ul className="divide-y divide-border border-t border-border">{group.items.map(renderItem)}</ul>}
          </section>
        );
      })}
    </div>
  );
}
