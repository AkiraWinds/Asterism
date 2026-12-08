"use client";

// Renders a concept's persisted annotations — human comments left on past
// review-queue merge/keep_separate decisions (see ReviewQueuePanel.tsx for
// where they're written). Self-contained: fetches its own data by
// conceptId, re-fetching whenever the id changes (i.e. whenever the
// selected graph node changes). Edit/delete are immediate, no approval
// step — a human editing their own note needs no review queue.

import { useEffect, useState } from "react";
import {
  ConceptAnnotation,
  deleteConceptAnnotation,
  getConceptAnnotations,
  updateConceptAnnotation,
} from "@/lib/api";

export function ConceptAnnotationsPanel({ conceptId }: { conceptId: string }) {
  const [annotations, setAnnotations] = useState<ConceptAnnotation[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    let stale = false;
    setAnnotations(null);
    setError(null);
    setEditingId(null);
    getConceptAnnotations(conceptId)
      .then((result) => {
        if (!stale) setAnnotations(result);
      })
      .catch((err) => {
        if (!stale) setError(err instanceof Error ? err.message : "Failed to load annotations");
      });
    return () => {
      stale = true;
    };
  }, [conceptId]);

  async function handleSaveEdit(id: string) {
    setBusyId(id);
    try {
      const updated = await updateConceptAnnotation(id, draft);
      setAnnotations((prev) => (prev ?? []).map((a) => (a.id === id ? updated : a)));
      setEditingId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update annotation");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(id: string) {
    setBusyId(id);
    try {
      await deleteConceptAnnotation(id);
      setAnnotations((prev) => (prev ?? []).filter((a) => a.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete annotation");
    } finally {
      setBusyId(null);
    }
  }

  if (error) {
    return <p className="mt-4 text-sm text-destructive">Couldn&apos;t load annotations: {error}</p>;
  }
  if (!annotations || annotations.length === 0) {
    return null;
  }

  return (
    <div className="mt-4">
      <p className="text-sm font-medium text-foreground">Notes</p>
      <ul className="mt-1 flex flex-col gap-2">
        {annotations.map((a) => {
          const isEditing = editingId === a.id;
          const isBusy = busyId === a.id;
          const verb = a.decision === "merge" ? "merged with" : "kept separate from";
          return (
            <li key={a.id} className="rounded-md border border-border bg-card p-2 text-xs">
              <p className="text-muted-foreground">
                {verb} <span className="font-medium">{a.related_term}</span>
              </p>
              {isEditing ? (
                <>
                  <textarea
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    rows={2}
                    className="mt-1 w-full rounded border border-border bg-background p-1 text-xs text-foreground"
                  />
                  <div className="mt-1 flex gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleSaveEdit(a.id)}
                      className="text-accent hover:underline disabled:opacity-60"
                    >
                      {isBusy ? "Saving…" : "Save"}
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => setEditingId(null)}
                      className="text-muted-foreground hover:underline"
                    >
                      Cancel
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <p className="mt-1 text-foreground">{a.comment}</p>
                  <div className="mt-1 flex gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        setEditingId(a.id);
                        setDraft(a.comment);
                      }}
                      className="text-accent hover:underline disabled:opacity-60"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleDelete(a.id)}
                      className="text-destructive hover:underline disabled:opacity-60"
                    >
                      {isBusy ? "Deleting…" : "Delete"}
                    </button>
                  </div>
                </>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
