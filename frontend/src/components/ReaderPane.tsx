"use client";

// The middle-pane reader/analysis view for one selected source. Extracted
// from the old /sources/[id] page as part of the unified-workspace redesign
// — same fetch/auto-analyze/tabs/selection-toolbar logic, now parameterized
// by `sourceId` instead of owning its own route, plus a scroll-progress bar
// and auto-read mechanic that didn't exist before. See
// docs/superpowers/specs/2026-08-18-unified-reader-layout-design.md.
import { useCallback, useEffect, useRef, useState } from "react";
import { analyzeSource, getSource, markSourceRead, SourceDetail } from "@/lib/api";
import { TriageStrip } from "./TriageStrip";
import { Button } from "@/components/ui";
import { ChatCircle } from "@phosphor-icons/react";
import { useChatPanelControls } from "./WorkspaceLayout";
import { AnalysisTabs, AnalysisTab } from "./AnalysisTabs";
import { SelectionToolbar } from "./SelectionToolbar";
import { PreviewOnlyNotice } from "./PreviewOnlyNotice";
import { SourceLink } from "./SourceLink";

// Scrolling the Reader tab to (at least) this fraction of its scrollable
// height, and staying there this long, auto-marks the source read. Viewing
// only the AI-summary tabs never counts — see the "Read/Unread Tracking"
// section of the design spec linked above.
const READ_SCROLL_THRESHOLD = 0.98;
const READ_DWELL_MS = 3000;

export function ReaderPane({
  sourceId,
  onMarkedRead,
  onHighlightSelected,
  onHighlightCleared,
}: {
  sourceId: string;
  onMarkedRead: (sourceId: string, readAt: string) => void;
  onHighlightSelected: (text: string) => void;
  onHighlightCleared: () => void;
}) {
  const chatControls = useChatPanelControls();
  const [source, setSource] = useState<SourceDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<AnalysisTab>("reader");
  const [scrollPct, setScrollPct] = useState(0);
  const contentRef = useRef<HTMLDivElement>(null);
  const paneRef = useRef<HTMLDivElement>(null);
  const autoAnalyzeStarted = useRef(false);
  const alreadyMarkedRead = useRef(false);
  const dwellTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Guards the "content fits on screen without scrolling" auto-read path
  // below: without it, an article the user has merely selected — never
  // actually scrolled, clicked, or touched a key in — could get silently
  // marked read after READ_DWELL_MS with zero reading intent. Set true by
  // the pane's scroll handler and by a pointerdown/keydown listener on the
  // pane container; the normal scroll-to-98%-and-dwell path already requires
  // a real scroll event to fire at all, so it doesn't need this guard.
  const hasInteractedRef = useRef(false);
  // Always holds the *current* sourceId prop. getSource/analyzeSource are
  // async and can resolve after the user has already switched to a different
  // source — every .then/.catch below compares against this ref (not just
  // the sourceId it closed over) before touching state, so a stale response
  // for a source we've navigated away from can never bleed into what's
  // currently rendered.
  const currentSourceIdRef = useRef(sourceId);

  // Switching sources resets everything — this component is reused across
  // selections rather than remounted (sourceId is state, not a route param).
  useEffect(() => {
    currentSourceIdRef.current = sourceId;
    const requestedSourceId = sourceId;
    // This effect intentionally resets all reader state when `sourceId`
    // changes, because ReaderPane is reused across selections rather than
    // remounted (see the currentSourceIdRef comment above) — the alternative
    // (`key`-based remount) would drop the async-response race guard that
    // comment documents.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSource(null);
    setLoadError(null);
    setError(null);
    setAnalyzing(false);
    setActiveTab("reader");
    setScrollPct(0);
    autoAnalyzeStarted.current = false;
    alreadyMarkedRead.current = false;
    hasInteractedRef.current = false;
    if (dwellTimeoutRef.current) {
      clearTimeout(dwellTimeoutRef.current);
      dwellTimeoutRef.current = null;
    }
    getSource(sourceId)
      .then((s) => {
        if (currentSourceIdRef.current !== requestedSourceId) return;
        setSource(s);
        alreadyMarkedRead.current = s.read_at !== null;
      })
      .catch((err) => {
        if (currentSourceIdRef.current !== requestedSourceId) return;
        setLoadError(err instanceof Error ? err.message : "Failed to load source");
      });
  }, [sourceId]);

  const handleAnalyzeRef = useRef<() => void>(() => {});

  async function handleAnalyze() {
    const requestedSourceId = sourceId;
    setError(null);
    setAnalyzing(true);
    try {
      const analysis = await analyzeSource(sourceId);
      if (currentSourceIdRef.current !== requestedSourceId) return;
      setSource((prev) => (prev ? { ...prev, analysis } : prev));
    } catch (err) {
      if (currentSourceIdRef.current !== requestedSourceId) return;
      setError(err instanceof Error ? err.message : "Failed to analyze source");
    } finally {
      if (currentSourceIdRef.current === requestedSourceId) setAnalyzing(false);
    }
  }
  // Keep the ref pointed at the latest closure so the auto-analyze effect
  // below can call it without listing `handleAnalyze` (a new function every
  // render) as a dependency.
  useEffect(() => {
    handleAnalyzeRef.current = handleAnalyze;
  });

  // A freshly created source has no analysis.json yet — start it automatically
  // instead of leaving it behind a manual "Analyze" click.
  useEffect(() => {
    if (source && !source.analysis && !autoAnalyzeStarted.current) {
      autoAnalyzeStarted.current = true;
      handleAnalyzeRef.current();
    }
  }, [source]);

  // Shared by handlePaneScroll and the tab-switch effect below: both need to
  // start/stop the same "sat at (effectively) 100% for READ_DWELL_MS"
  // countdown that ends in marking the source read.
  const clearDwellTimer = useCallback(() => {
    if (dwellTimeoutRef.current) {
      clearTimeout(dwellTimeoutRef.current);
      dwellTimeoutRef.current = null;
    }
  }, []);

  const startDwellTimer = useCallback(() => {
    if (dwellTimeoutRef.current) return;
    dwellTimeoutRef.current = setTimeout(() => {
      dwellTimeoutRef.current = null;
      alreadyMarkedRead.current = true;
      markSourceRead(sourceId)
        .then(({ read_at }) => onMarkedRead(sourceId, read_at))
        .catch((err) => console.error("Failed to mark source read:", err));
    }, READ_DWELL_MS);
  }, [sourceId, onMarkedRead]);

  // Each tab is a fresh reading position — reset scroll and any pending
  // dwell timer from a previous tab when switching. Keyed on the source's id,
  // not its analysis: the Reader content is mounted as soon as the source
  // loads, and analysis landing mid-read must not yank the pane back to the
  // top.
  useEffect(() => {
    const el = paneRef.current;
    el?.scrollTo({ top: 0 });
    clearDwellTimer();
    if (activeTab === "reader" && source != null && el && el.scrollHeight <= el.clientHeight) {
      // Content fits on screen without scrolling — no "scroll" DOM event will
      // ever fire, so a scroll-driven check alone would never see this
      // reach 100%. Treat "nothing left to scroll" the same as "scrolled all
      // the way down" and let the same dwell timer decide whether it counts
      // as read — but only once the user has actually interacted with the
      // pane (see hasInteractedRef above), so merely selecting an article
      // that happens to fit on screen doesn't silently arm the timer.
      setScrollPct(1);
      if (!alreadyMarkedRead.current && hasInteractedRef.current) startDwellTimer();
    } else {
      setScrollPct(0);
    }
    // `source` is deliberately not a dependency: only a new source (its id)
    // is a fresh reading position, not every update to it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, source?.id, startDwellTimer, clearDwellTimer]);

  useEffect(() => {
    return () => {
      if (dwellTimeoutRef.current) clearTimeout(dwellTimeoutRef.current);
    };
  }, []);

  function handlePaneScroll() {
    hasInteractedRef.current = true;
    if (activeTab !== "reader") return;
    const el = paneRef.current;
    if (!el) return;
    const scrollable = el.scrollHeight - el.clientHeight;
    const pct = scrollable <= 0 ? 1 : el.scrollTop / scrollable;
    setScrollPct(pct);

    if (alreadyMarkedRead.current) return;
    if (pct >= READ_SCROLL_THRESHOLD) {
      startDwellTimer();
    } else {
      clearDwellTimer();
    }
  }

  // Covers the "fits on screen without scrolling" case: a scroll event will
  // never fire for such content, so the first real interaction of any kind
  // (pointer or keyboard) is what arms the dwell timer instead — see
  // hasInteractedRef above.
  function handlePaneInteract() {
    if (hasInteractedRef.current) return;
    hasInteractedRef.current = true;
    const el = paneRef.current;
    if (
      activeTab === "reader" &&
      source != null &&
      el &&
      el.scrollHeight <= el.clientHeight &&
      !alreadyMarkedRead.current
    ) {
      startDwellTimer();
    }
  }

  if (loadError) {
    return (
      <p className="px-14 py-10 text-[0.8125rem] text-destructive">Couldn&apos;t load this source: {loadError}</p>
    );
  }

  if (!source) {
    return <p className="px-14 py-10 font-serif italic text-muted-foreground">Loading…</p>;
  }

  return (
    <div className="relative flex h-full flex-col">
      {/* 2px read-progress line flush under the nav (Reader tab only). */}
      <div className="h-0.5 shrink-0 bg-border">
        {activeTab === "reader" && (
          <div
            className="h-0.5 bg-accent transition-[width]"
            style={{ width: `${Math.round(scrollPct * 100)}%` }}
          />
        )}
      </div>
      {chatControls.collapsed && (
        <Button onClick={chatControls.expand} className="absolute right-6 top-4 z-10 h-8 bg-background">
          <ChatCircle size={14} /> Ask
        </Button>
      )}
      <div
        ref={paneRef}
        onScroll={handlePaneScroll}
        onPointerDown={handlePaneInteract}
        onKeyDown={handlePaneInteract}
        tabIndex={-1}
        className="@container flex-1 overflow-y-auto px-6 py-8 outline-none"
      >
        {/* One centered reading column for header, tabs and body. In a pane
            640px+ wide it takes 80% of the pane, but never less than 640px,
            so widening the pane never narrows the column (a plain 80% would
            drop from 640px to 512px at the breakpoint). It's capped at 48rem
            so a very wide pane (chat collapsed, big monitor) can't stretch
            lines past ~85 characters; the cap is in rem, so A+/A- widens or
            narrows it with the text. Narrower panes keep the px-6 gutter.
            The @min-* variants size against the nearest *ancestor*
            @container (this pane), never the element that declares it,
            which is why they live here and not on the pane itself. */}
        <div className="mx-auto max-w-[48rem] @min-[640px]:w-[max(80%,640px)]">
          <h1 className="font-serif text-[1.875rem] font-medium leading-[1.15] tracking-tight text-foreground @min-[560px]:text-[2.625rem]">
            {source.title}
          </h1>

          {source.source_url && <SourceLink url={source.source_url} />}

          {source.preview_only && <PreviewOnlyNotice />}

          {source.analysis?.triage && <TriageStrip triage={source.analysis.triage} />}

          {analyzing && !source.analysis && (
            <p role="status" className="mt-4 text-[0.8125rem] italic text-muted-foreground">
              Analyzing… Digest, Critique and Claims fill in when it&apos;s done.
            </p>
          )}

          {error && <p className="mt-4 text-[0.8125rem] text-destructive">{error}</p>}

          <div ref={contentRef}>
            {/* The article is readable right away; analysis (usually already
                started in the background when the source was added) fills in
                the AI tabs and the triage strip when it lands. */}
            <AnalysisTabs
              sourceId={source.id}
              title={source.title}
              content={source.content}
              analysis={source.analysis}
              onRetry={handleAnalyze}
              retrying={analyzing}
              active={activeTab}
              onTabChange={setActiveTab}
            />
          </div>
        </div>
      </div>

      <SelectionToolbar
        sourceId={sourceId}
        containerRef={contentRef}
        onHighlightSelected={onHighlightSelected}
        onSelectionCleared={onHighlightCleared}
      />
    </div>
  );
}
