"use client";

// Medium-confidence dedup queue (GET /graph/review-queue) as a floating card
// over the canvas (handoff 5.2): the first entry inline, "See all" opens a
// right-side drawer with every entry. Entries name concept IDs, so labels are
// resolved from the graph the page already loaded. Hidden when empty.
import { useEffect, useMemo, useState } from "react";
import { X } from "@phosphor-icons/react";
import { GraphViewNode, ReviewQueueEntry, getReviewQueue, resolveReviewQueueEntry } from "@/lib/api";
import { Button, FloatCard, TextAction } from "./ui";

export function ReviewQueuePanel({
  nodes,
  onResolved,
}: {
  nodes: GraphViewNode[];
  onResolved?: () => void;
}) {
  const [entries, setEntries] = useState<ReviewQueueEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [resolvingId, setResolvingId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const nodesById = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);

  useEffect(() => {
    getReviewQueue()
      .then(setEntries)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load review queue"));
  }, []);

  async function handleResolve(entryId: string, action: "merge" | "keep_separate") {
    if (resolvingId) return;
    setResolvingId(entryId);
    setError(null);
    try {
      await resolveReviewQueueEntry(entryId, action);
      setEntries((prev) => {
        const next = (prev ?? []).filter((e) => e.id !== entryId);
        if (next.length === 0) setDrawerOpen(false);
        return next;
      });
      onResolved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve entry");
    } finally {
      setResolvingId(null);
    }
  }

  if (error && !entries) {
    return (
      <p className="absolute right-5 top-5 text-[0.75rem] text-destructive/80">
        Couldn&apos;t load the review queue: {error}
      </p>
    );
  }
  if (!entries || entries.length === 0) return null;

  const entryView = (entry: ReviewQueueEntry) => {
    const candidate = nodesById.get(entry.candidate_concept_id)?.term ?? entry.candidate_concept_id;
    const existing = nodesById.get(entry.existing_concept_id)?.term ?? entry.existing_concept_id;
    const busy = resolvingId === entry.id;
    return (
      <div key={entry.id}>
        <p className="font-serif text-[1rem] leading-[1.35] text-foreground">
          Merge &ldquo;{candidate}&rdquo; into &ldquo;{existing}&rdquo;?
        </p>
        {entry.llm_judgment && (
          <p className="mt-1.5 text-[0.78125rem] leading-[1.5] text-muted-foreground">{entry.llm_judgment}</p>
        )}
        <div className="mt-3 flex gap-2">
          <Button variant="primary" disabled={busy} onClick={() => handleResolve(entry.id, "merge")}>
            {busy ? "Working…" : "Merge"}
          </Button>
          <Button variant="secondary" disabled={busy} onClick={() => handleResolve(entry.id, "keep_separate")}>
            Keep separate
          </Button>
        </div>
      </div>
    );
  };

  return (
    <>
      <FloatCard className="absolute right-5 top-5 z-10 w-[300px] p-4">
        <div className="mb-3 flex items-baseline justify-between">
          <span className="sc text-[0.75rem] text-accent">{entries.length} to review</span>
          {entries.length > 1 && <TextAction onClick={() => setDrawerOpen(true)}>See all</TextAction>}
        </div>
        {entryView(entries[0])}
        {error && <p className="mt-2 text-[0.75rem] text-destructive/80">{error}</p>}
      </FloatCard>

      {drawerOpen && (
        <div className="fixed inset-0 z-40 flex justify-end bg-foreground/10" onClick={() => setDrawerOpen(false)}>
          <aside
            role="dialog"
            aria-label="Concepts to review"
            className="flex h-full w-[420px] flex-col border-l border-border bg-background shadow-[var(--shadow-float)]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex h-14 items-center justify-between border-b border-border px-7">
              <span className="sc text-[0.75rem] text-accent">{entries.length} to review</span>
              <button
                type="button"
                aria-label="Close"
                onClick={() => setDrawerOpen(false)}
                className="text-muted-foreground hover:text-foreground"
              >
                <X size={14} />
              </button>
            </div>
            <div className="flex-1 divide-y divide-border overflow-y-auto px-7">
              {entries.map((e) => (
                <div key={e.id} className="py-5">
                  {entryView(e)}
                </div>
              ))}
            </div>
            {error && <p className="px-7 py-3 text-[0.75rem] text-destructive/80">{error}</p>}
          </aside>
        </div>
      )}
    </>
  );
}
