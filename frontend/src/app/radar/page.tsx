// frontend/src/app/radar/page.tsx
"use client";

// Radar as its own page (handoff 5.3): title row with sort + refresh, a
// centred hairline feed, and a 300px right column for boost topics and feed
// sources. The page owns `items` (refresh replaces it, the feed mutates it) and
// `sources` (the feed shows source names, the title row the latest fetch time).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  dismissStaleRadarItems,
  FeedSource,
  listFeedSources,
  listRadarItems,
  RadarItem,
  RadarRefreshJob,
  restoreRadarItems,
} from "@/lib/api";
import { isStale, STALE_DAYS } from "@/lib/radarDays";
import { RadarRefreshProgress } from "@/components/RadarRefreshProgress";
import { useRadarRefresh } from "@/lib/useRadarRefresh";
import { PageTitleRow } from "@/components/PageTitleRow";
import { RadarRefreshBar } from "@/components/RadarRefreshBar";
import { RadarItemFeed } from "@/components/RadarItemFeed";
import { RadarFeedSources } from "@/components/RadarFeedSources";
import { RadarBoostTopics } from "@/components/RadarBoostTopics";
import { Button, FloatCard, Segmented, Star, TextAction } from "@/components/ui";
import { relativeTime } from "@/lib/relativeTime";

type SortKey = "relevance" | "quality";

const UNDO_MS = 8000;

/** "Clear N older than 5 days" with a confirm card that explains what goes. */
function ClearStaleControl({ count, onClear }: { count: number; onClear: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await onClear();
      setOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to clear old items");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div ref={ref} className="relative">
      <TextAction muted aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        Clear {count} older than {STALE_DAYS} days
      </TextAction>
      {open && (
        <FloatCard role="dialog" aria-label={`Clear ${count} articles?`} className="absolute right-0 top-full z-20 mt-3 w-[20rem] p-5">
          <p className="font-serif text-[1.125rem] text-foreground">
            Clear {count} {count === 1 ? "article" : "articles"}?
          </p>
          <p className="mt-2 text-[0.8125rem] leading-[1.55] text-muted-foreground">
            {count === 1 ? "This has" : "These have"} been on Radar for {STALE_DAYS}+ days and you haven&apos;t added{" "}
            {count === 1 ? "it" : "them"}. Articles already in your library stay.
          </p>
          {error && <p className="mt-2 text-[0.8125rem] text-destructive/80">{error}</p>}
          <div className="mt-4 flex items-center justify-end gap-4">
            <TextAction muted onClick={() => setOpen(false)} disabled={busy}>
              Cancel
            </TextAction>
            <Button variant="primary" onClick={confirm} disabled={busy}>
              {busy ? "Clearing…" : `Clear ${count}`}
            </Button>
          </div>
        </FloatCard>
      )}
    </div>
  );
}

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

  const staleCount = items.filter((i) => isStale(i)).length;

  async function clearStale() {
    const ids = await dismissStaleRadarItems(STALE_DAYS);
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
  const newToday = items.filter((i) => isToday(i.created_at)).length;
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
        {staleCount > 0 && <ClearStaleControl count={staleCount} onClear={clearStale} />}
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

      {cleared && cleared.length > 0 && (
        <div role="status" className="pointer-events-none fixed inset-x-0 bottom-8 z-30 flex justify-center">
          <FloatCard className="pointer-events-auto flex items-center gap-6 px-5 py-3">
            <span className="flex items-center gap-2 text-[0.8125rem] text-foreground">
              <Star size={10} />
              {cleared.length} cleared
            </span>
            <TextAction onClick={undoClear}>Undo</TextAction>
          </FloatCard>
        </div>
      )}
    </div>
  );
}
