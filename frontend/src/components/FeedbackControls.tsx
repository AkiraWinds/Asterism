"use client";

// Per-item feedback (up/down) + promote-to-graph action, shared across
// DigestView (concepts), ClaimsView, and CritiqueView. The parent view owns
// fetching feedback.json once and matching each rendered item to its entry
// by (kind, section, content) — this component only renders state and fires
// the two mutations (PUT rating, POST promote). See
// docs/superpowers/specs/2026-08-01-analysis-feedback-promote-design.md.
//
// Redesign: small muted icons that turn indigo when active.
import { useState } from "react";
import { ThumbsDown, ThumbsUp } from "@phosphor-icons/react";
import { Feedback, FeedbackKind, putFeedback, promoteFeedback } from "@/lib/api";
import { cx, TextAction } from "@/components/ui";

export function FeedbackControls({
  sourceId,
  kind,
  content,
  section,
  term,
  existingFeedback,
  onFeedbackChange,
}: {
  sourceId: string;
  kind: FeedbackKind;
  content: string;
  section?: string;
  term?: string;
  existingFeedback: Feedback | null;
  onFeedbackChange: (updated: Feedback) => void;
}) {
  const [isRating, setIsRating] = useState(false);
  const [isPromoting, setIsPromoting] = useState(false);
  // Shared between rating and promoting: both mutations can fail (network,
  // validation, or — for promote — a graph pipeline error reported via HTTP
  // 200 + extraction_error), and both should surface visibly rather than
  // failing silently.
  const [feedbackError, setFeedbackError] = useState<string | null>(null);

  async function handleRate(rating: "up" | "down") {
    if (isRating) return;
    setIsRating(true);
    setFeedbackError(null);
    try {
      const updated = await putFeedback(sourceId, kind, content, rating, { section, term });
      onFeedbackChange(updated);
    } catch (err) {
      setFeedbackError(err instanceof Error ? err.message : "Failed to rate");
    } finally {
      setIsRating(false);
    }
  }

  async function handlePromote() {
    if (isPromoting || !existingFeedback) return;
    setIsPromoting(true);
    setFeedbackError(null);
    try {
      const result = await promoteFeedback(sourceId, existingFeedback.id);
      // The backend returns HTTP 200 with extraction_error set (not a 4xx/5xx)
      // when the highlight was saved and feedback marked promoted, but the
      // graph pipeline itself failed (ConfigError/ProviderError) — so nothing
      // was actually added to the graph. promoted: true still correctly
      // reflects the backend's persisted state; the error just needs to be
      // surfaced alongside it rather than silently dropped.
      onFeedbackChange({ ...existingFeedback, promoted: true, promoted_at: new Date().toISOString() });
      if (result.extraction_error) {
        setFeedbackError(result.extraction_error);
      }
    } catch (err) {
      setFeedbackError(err instanceof Error ? err.message : "Failed to promote");
    } finally {
      setIsPromoting(false);
    }
  }

  const iconClass = (active: boolean) =>
    cx(
      "rounded p-0.5 transition-colors duration-150 disabled:opacity-50",
      active ? "text-accent" : "text-muted-foreground hover:text-foreground"
    );

  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-[0.75rem]">
      <button
        type="button"
        aria-label="Good"
        aria-pressed={existingFeedback?.rating === "up"}
        disabled={isRating}
        onClick={() => handleRate("up")}
        className={iconClass(existingFeedback?.rating === "up")}
      >
        <ThumbsUp size={14} weight={existingFeedback?.rating === "up" ? "fill" : "light"} />
      </button>
      <button
        type="button"
        aria-label="Bad"
        aria-pressed={existingFeedback?.rating === "down"}
        disabled={isRating}
        onClick={() => handleRate("down")}
        className={iconClass(existingFeedback?.rating === "down")}
      >
        <ThumbsDown size={14} weight={existingFeedback?.rating === "down" ? "fill" : "light"} />
      </button>
      {existingFeedback?.rating === "up" && (
        <TextAction
          disabled={isPromoting || existingFeedback.promoted}
          onClick={handlePromote}
          muted={existingFeedback.promoted}
          className="text-[0.75rem]"
        >
          {existingFeedback.promoted ? "✓ In graph" : isPromoting ? "Promoting…" : "Promote to graph"}
        </TextAction>
      )}
      {feedbackError && <span className="text-destructive">{feedbackError}</span>}
    </span>
  );
}
