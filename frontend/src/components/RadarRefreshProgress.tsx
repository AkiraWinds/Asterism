"use client";

// Live progress for a Radar refresh, shown under the title row: a 1px indigo
// progress line, the current step and item, the four steps with ✓ / ● / ○,
// time left + elapsed, and feed errors as one quiet line. When the run ends it
// switches to "Done · n new items in …" (or the error + Retry).
import { useEffect, useState } from "react";
import { RadarRefreshJob, RadarRefreshPhase } from "@/lib/api";
import { Button, TextAction } from "./ui";
import { cx } from "./ui/cx";

const STEPS: { phase: RadarRefreshPhase; label: string; doneLabel: (j: StepCounts) => string }[] = [
  { phase: "fetching", label: "Fetching feeds", doneLabel: (c) => `Fetched ${c.feeds} ${c.feeds === 1 ? "feed" : "feeds"}` },
  { phase: "filtering", label: "Filtering", doneLabel: (c) => (c.candidates !== null && c.shortlist !== null ? `Filtered ${c.candidates} → ${c.shortlist}` : "Filtered") },
  { phase: "judging", label: "Judging articles", doneLabel: (c) => `Judged ${c.shortlist ?? 0}` },
  { phase: "saving", label: "Saving", doneLabel: () => "Saved" },
];
const ORDER: RadarRefreshPhase[] = ["fetching", "filtering", "judging", "saving"];

type StepCounts = { feeds: number; candidates: number | null; shortlist: number | null };

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  const rest = s % 60;
  return rest ? `${m} min ${String(rest).padStart(2, "0")} s` : `${m} min`;
}

function currentLine(job: RadarRefreshJob): string {
  const step = STEPS.find((s) => s.phase === job.phase)?.label ?? "Working";
  const count =
    job.phase === "fetching" || job.phase === "judging"
      ? job.total > 0
        ? ` · ${Math.min(job.done + 1, job.total)} of ${job.total}`
        : ""
      : job.phase === "filtering" && job.total > 0
        ? ` · ${job.total} candidates`
        : "";
  return `${step}${count}`;
}

export function RadarRefreshProgress({
  job,
  onRetry,
  onDismiss,
}: {
  job: RadarRefreshJob;
  onRetry: () => void;
  onDismiss: () => void;
}) {
  // Elapsed ticks every second on the client, anchored to the server's
  // elapsed_seconds from the last poll so clock skew doesn't matter.
  const [anchor, setAnchor] = useState(() => ({ elapsed: job.elapsed_seconds, at: Date.now() }));
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setAnchor({ elapsed: job.elapsed_seconds, at: Date.now() });
  }, [job.elapsed_seconds]);
  useEffect(() => {
    if (job.status !== "running") return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [job.status]);

  // Remember counts from earlier phases so finished steps can say what they did.
  const [counts, setCounts] = useState<StepCounts>({ feeds: 0, candidates: null, shortlist: null });
  useEffect(() => {
    setCounts((c) => {
      if (job.phase === "fetching") return { ...c, feeds: job.total };
      if (job.phase === "filtering") return { ...c, candidates: job.total };
      if (job.phase === "judging") return { ...c, shortlist: job.total };
      return c;
    });
  }, [job.phase, job.total]);

  const running = job.status === "running";
  const elapsed = running ? anchor.elapsed + (now - anchor.at) / 1000 : job.elapsed_seconds;
  const eta = running && job.eta_seconds !== null ? Math.max(0, job.eta_seconds - (now - anchor.at) / 1000) : null;
  const pct = Math.round((job.status === "done" ? 1 : job.progress) * 100);
  const phaseIndex = ORDER.indexOf(job.phase);

  return (
    <section
      aria-label="Radar refresh progress"
      aria-live="polite"
      className="border-b border-border py-5"
    >
      <div className="flex flex-col gap-2.5">
        <div className="flex items-center gap-3">
          <div
            className="relative h-px flex-1 bg-border"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={pct}
          >
            <div
              className={cx(
                "absolute inset-y-0 left-0 -top-px h-[2px] transition-[width] duration-500",
                job.status === "error" ? "bg-destructive/70" : "bg-accent",
              )}
              style={{ width: `${pct}%` }}
            />
          </div>
          <span className="w-10 text-right text-[0.75rem] tabular-nums text-muted-foreground">{pct}%</span>
        </div>

        {running && (
          <p className="truncate text-[0.875rem] text-foreground">
            {currentLine(job)}
            {job.current_label && (
              <span className="text-muted-foreground"> · {job.current_label}</span>
            )}
          </p>
        )}
        {job.status === "done" && (
          <p className="text-[0.875rem] text-foreground">
            <span className="text-accent">✓</span> Done · {job.new_count ?? 0}{" "}
            {job.new_count === 1 ? "new item" : "new items"} in {formatDuration(job.elapsed_seconds)}
          </p>
        )}
        {job.status === "error" && (
          <p className="text-[0.875rem] text-destructive/80">Refresh failed: {job.error}</p>
        )}

        <ol className="flex flex-wrap gap-x-5 gap-y-1 text-[0.75rem]">
          {STEPS.map((step, i) => {
            const state =
              job.status === "done" || i < phaseIndex ? "done" : i === phaseIndex && running ? "active" : "todo";
            return (
              <li
                key={step.phase}
                className={cx(
                  "flex items-center gap-1.5",
                  state === "done" && "text-foreground",
                  state === "active" && "font-medium text-accent",
                  state === "todo" && "text-muted-foreground/70",
                )}
              >
                <span aria-hidden className="w-3 text-center">
                  {state === "done" ? "✓" : state === "active" ? "●" : "○"}
                </span>
                {state === "done" ? step.doneLabel(counts) : step.label}
              </li>
            );
          })}
        </ol>

        {job.errors.length > 0 && (
          <p className="text-[0.75rem] text-destructive/80">{job.errors.join(" · ")}</p>
        )}
        <div className="flex items-center gap-4 text-[0.75rem] text-muted-foreground">
          {running && (
            <span className="tabular-nums">
              {eta === null ? "estimating…" : eta < 2 ? "almost done" : `about ${formatDuration(eta)} left`} ·{" "}
              {formatDuration(elapsed)} elapsed
            </span>
          )}
          <span className="flex-1" />
          {job.status === "error" && <Button onClick={onRetry}>Retry</Button>}
          {!running && (
            <TextAction muted onClick={onDismiss}>
              Hide
            </TextAction>
          )}
        </div>

      </div>
    </section>
  );
}
