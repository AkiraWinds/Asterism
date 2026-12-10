"use client";

// The Radar page's one-click cleanup: "Clear N older than 5 days" with a
// confirm card that explains what goes, and the "N cleared · Undo" toast.
import { useEffect, useRef, useState } from "react";
import { STALE_DAYS } from "@/lib/radarDays";
import { Button, FloatCard, Star, TextAction } from "./ui";

export const UNDO_MS = 8000;

/** "Clear N older than 5 days" with a confirm card that explains what goes. */
export function ClearStaleControl({ count, onClear }: { count: number; onClear: () => Promise<void> }) {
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

/** Bottom-centre toast after a clear; the page hides it after UNDO_MS. */
export function ClearedToast({ count, onUndo }: { count: number; onUndo: () => void }) {
  return (
    <div role="status" className="pointer-events-none fixed inset-x-0 bottom-8 z-30 flex justify-center">
      <FloatCard className="pointer-events-auto flex items-center gap-6 px-5 py-3">
        <span className="flex items-center gap-2 text-[0.8125rem] text-foreground">
          <Star size={10} />
          {count} cleared
        </span>
        <TextAction onClick={onUndo}>Undo</TextAction>
      </FloatCard>
    </div>
  );
}
