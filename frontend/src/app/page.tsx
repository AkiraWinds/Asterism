"use client";

// The unified workspace: Library/Radar list (column 1), reader+analysis for
// the selected source (column 2+3 combined), and chat scoped to that source
// (column 4). Replaces the old separate home list, /sources/[id], and /radar
// pages — see docs/superpowers/specs/2026-08-18-unified-reader-layout-design.md.
import { useCallback, useEffect, useState } from "react";
import { deleteSource, listSources, SourceSummary } from "@/lib/api";
import { LibraryColumn } from "@/components/LibraryColumn";
import { ReaderPane } from "@/components/ReaderPane";
import { ChatPanel } from "@/components/ChatPanel";
import { WorkspaceLayout } from "@/components/WorkspaceLayout";
import { Star } from "@/components/ui";

export default function WorkspacePage() {
  const [sources, setSources] = useState<SourceSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [attachedHighlight, setAttachedHighlight] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    // Deep-link support: since source selection is pure client state (no
    // /sources/[id] route exists — see the file header comment), a link
    // pointing here with "?source=<id>" (the graph view's "Open source →"
    // and wiki-page source citations both use this) needs something to
    // read it on load. Read-once on mount, plain window.location rather
    // than next/navigation's useSearchParams, since this page is otherwise
    // statically rendered and useSearchParams would force it into a
    // Suspense boundary for no benefit here — nothing needs to react to
    // the URL changing after mount, only its initial value.
    const sourceParam = new URLSearchParams(window.location.search).get("source");
    listSources().then((list) => {
      setSources(list);
      if (sourceParam) setSelectedId(sourceParam);
    });
  }, []);

  function handleSelect(id: string) {
    setSelectedId(id);
    // A highlight attached from a previously open article shouldn't silently
    // carry over as chat context for a different one.
    setAttachedHighlight(null);
  }

  async function handleDelete(id: string) {
    try {
      await deleteSource(id);
      setSources((prev) => prev.filter((s) => s.id !== id));
      if (selectedId === id) setSelectedId(null);
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "Failed to delete source");
    }
  }

  function handleCreated(source: SourceSummary) {
    setSources((prev) => [source, ...prev]);
    handleSelect(source.id);
  }

  // Stable identity (useCallback, not a plain function) is required here:
  // this is passed to ReaderPane as `onMarkedRead`, which its dwell-timer
  // useCallback depends on, which its scroll-reset effect in turn depends
  // on. An unstable reference here made that effect re-fire — and reset
  // the reader's scroll position to the top — on every unrelated parent
  // re-render, e.g. every text selection (which updates attachedHighlight).
  const handleMarkedRead = useCallback((id: string, readAt: string) => {
    setSources((prev) => prev.map((s) => (s.id === id ? { ...s, read_at: readAt } : s)));
  }, []);

  // Same stability requirement as handleMarkedRead above: this is threaded
  // through ReaderPane to SelectionToolbar's effect deps, so an unstable
  // reference here would re-subscribe its selectionchange/mouseup/keydown
  // listeners (and, transitively, re-trigger the scroll-reset effect that
  // depends on onMarkedRead) on every unrelated parent re-render.
  const handleHighlightCleared = useCallback(() => setAttachedHighlight(null), []);

  return (
    <WorkspaceLayout
      autoCollapseChat={!selectedId}
      deleteError={
        deleteError && (
          <p className="border-b border-border py-2 pl-8 pr-5 text-[0.75rem] text-destructive">
            {deleteError}
          </p>
        )
      }
      libraryColumn={
        <LibraryColumn
          sources={sources}
          selectedId={selectedId}
          onSelect={handleSelect}
          onDelete={handleDelete}
          onCreated={handleCreated}
        />
      }
      readerPane={
        selectedId ? (
          <ReaderPane
            sourceId={selectedId}
            onMarkedRead={handleMarkedRead}
            onHighlightSelected={setAttachedHighlight}
            onHighlightCleared={handleHighlightCleared}
          />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-3 p-6">
            <Star size={14} />
            <p className="font-serif text-[1.125rem] italic text-muted-foreground">Pick something to read</p>
          </div>
        )
      }
      chatPanel={
        selectedId ? (
          <ChatPanel
            sourceId={selectedId}
            sourceTitle={sources.find((s) => s.id === selectedId)?.title}
            attachedHighlight={attachedHighlight}
            onClearAttachedHighlight={() => setAttachedHighlight(null)}
          />
        ) : (
          // Collapsed automatically (autoCollapseChat) while nothing is selected.
          <div />
        )
      }
    />
  );
}
