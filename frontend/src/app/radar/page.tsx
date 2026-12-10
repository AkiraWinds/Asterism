// frontend/src/app/radar/page.tsx
"use client";

// Radar as its own page (handoff 5.3): title row with sort + refresh, a
// centred hairline feed, and a 300px right column for boost topics and feed
// sources. The page owns `items` (refresh replaces it, the feed mutates it) and
// `sources` (the feed shows source names, the title row the latest fetch time).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  dismissRadarItems,
  FeedSource,
  listFeedSources,
  listRadarItems,
  RadarItem,
  RadarRefreshJob,
  restoreRadarItems,
} from "@/lib/api";
import { isPending, isStale } from "@/lib/radarDays";
import { ClearStaleControl, ClearedToast, UNDO_MS } from "@/components/RadarClearStale";
import { RadarRefreshProgress } from "@/components/RadarRefreshProgress";
import { useRadarRefresh } from "@/lib/useRadarRefresh";
import { PageTitleRow } from "@/components/PageTitleRow";
import { RadarRefreshBar } from "@/components/RadarRefreshBar";
import { RadarItemFeed } from "@/components/RadarItemFeed";
import { RadarFeedSources } from "@/components/RadarFeedSources";
import { RadarBoostTopics } from "@/components/RadarBoostTopics";
import { Segmented, Star } from "@/components/ui";
import { relativeTime } from "@/lib/relativeTime";

type SortKey = "relevance" | "quality";

function isToday(iso: string | null): boolean {
  if (!iso) return false;
  const d = new Date(iso);
  const now = new Date();
  return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
}

export default function RadarPage() {
  const [items, setItems] = useState<RadarItem[]>([]);
  const [sources, setSources] = useState<FeedSource[]>([]);
  const [loading, setLoading] = useState(true);
  const [itemsError, setItemsError] = useState<string | null>(null);
  const [sourcesError, setSourcesError] = useState<string | null>(null);
  const [refreshedAt, setRefreshedAt] = useState<string | null>(null);
  const [sort, setSort] = useState<SortKey>("relevance");
  const [cleared, setCleared] = useState<string[] | null>(null);
  const undoTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (undoTimer.current) clearTimeout(undoTimer.current);
  }, []);

  useEffect(() => {
    listRadarItems()
      .then(setItems)
      .catch((err) => setItemsError(err instanceof Error ? err.message : "Failed to load radar items"))
      .finally(() => setLoading(false));
    listFeedSources()
      .then(setSources)
      .catch((err) => setSourcesError(err instanceof Error ? err.message : "Failed to load feed sources"));
  }, []);

  // After a run ends (done or error), reload items and feed sources — fetch
  // status/time per source changed during the run.
  const handleFinished = useCallback((job: RadarRefreshJob) => {
    if (job.status === "done") setRefreshedAt(job.finished_at ?? new Date().toISOString());
    listRadarItems()
      .then((next) => {
        setItems(next);
        setItemsError(null);
      })
      .catch(() => {});
    listFeedSources().then(setSources).catch(() => {});
  }, []);
  const refresh = useRadarRefresh(handleFinished);

  const staleIds = items.filter((i) => isStale(i)).map((i) => i.id);

  // Send exactly the ids counted on screen, so "Clear N" clears N.
  async function clearStale() {
    const ids = await dismissRadarItems(staleIds);
    const gone = new Set(ids);
    setItems((prev) => prev.filter((i) => !gone.has(i.id)));
    if (undoTimer.current) clearTimeout(undoTimer.current);
    setCleared(ids);
    undoTimer.current = setTimeout(() => setCleared(null), UNDO_MS);
  }

  async function undoClear() {
    if (!cleared) return;
    const ids = cleared;
    if (undoTimer.current) clearTimeout(undoTimer.current);
    setCleared(null);
    try {
      await restoreRadarItems(ids);
      setItems(await listRadarItems());
    } catch (err) {
      setItemsError(err instanceof Error ? err.message : "Failed to restore items");
    }
  }

  const sorted = useMemo(() => {
    const key = sort === "relevance" ? "relevance_score" : "quality_score";
    return [...items].sort((a, b) => b[key] - a[key]);
  }, [items, sort]);

  // Best available "refreshed" time: this session's run, else the newest
  // last_fetched_at across feed sources.
  const lastRefresh =
    refreshedAt ??
    sources.reduce<string | null>(
      (latest, s) => (s.last_fetched_at && (!latest || s.last_fetched_at > latest) ? s.last_fetched_at : latest),
      null,
    );
  const newToday = items.filter((i) => isPending(i) && isToday(i.created_at)).length;
  const meta = [`${newToday} new today`, lastRefresh && `refreshed ${relativeTime(lastRefresh)}`]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageTitleRow title="Radar" meta={meta}>
        <Segmented<SortKey>
          aria-label="Sort by"
          value={sort}
          onChange={setSort}
          options={[
            { value: "relevance", label: "Relevance" },
            { value: "quality", label: "Quality" },
          ]}
        />
        {staleIds.length > 0 && <ClearStaleControl count={staleIds.length} onClear={clearStale} />}
        <RadarRefreshBar running={refresh.running} onStart={refresh.start} />
      </PageTitleRow>


      <div className="flex min-h-0 flex-1">
        <main className="min-w-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[45rem] px-8 py-4">
            {refresh.job && (
              <RadarRefreshProgress job={refresh.job} onRetry={refresh.start} onDismiss={refresh.dismiss} />
            )}
            {refresh.error && <p className="py-2 text-[0.8125rem] text-destructive/80">{refresh.error}</p>}
            {itemsError && <p className="py-2 text-[0.8125rem] text-destructive/80">{itemsError}</p>}
            {loading ? (
              <p className="py-10 font-serif italic text-muted-foreground">Loading…</p>
            ) : sorted.length === 0 && !itemsError ? (
              <div className="flex flex-col items-center gap-4 py-24 text-center">
                <Star size={14} />
                <p className="font-serif text-[1.25rem] italic text-muted-foreground">Nothing new yet.</p>
                <RadarRefreshBar running={refresh.running} onStart={refresh.start} />
              </div>
            ) : (
              <RadarItemFeed items={sorted} sources={sources} onItemsChange={setItems} />
            )}
          </div>
        </main>

        <aside className="flex w-[300px] shrink-0 flex-col gap-8 overflow-y-auto border-l border-border py-6 pl-7 pr-8">
          <RadarBoostTopics />
          <RadarFeedSources sources={sources} onSourcesChange={setSources} />
          {sourcesError && <p className="text-[0.75rem] text-destructive/80">{sourcesError}</p>}
          <p className="text-[0.75rem] italic text-muted-foreground">
            Ranking uses your concept graph + boost topics.
          </p>
        </aside>
      </div>

      {cleared && cleared.length > 0 && <ClearedToast count={cleared.length} onUndo={undoClear} />}
    </div>
  );
}
