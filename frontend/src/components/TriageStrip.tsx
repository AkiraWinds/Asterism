"use client";

import { useState } from "react";
import { CaretDown } from "@phosphor-icons/react";
import { Triage } from "@/lib/api";
import { cx } from "@/components/ui";

const ACTION_LABELS: Record<Triage["action"], string> = {
  must_read: "Must read",
  worth_reading: "Worth reading",
  skim: "Skim",
  summary_only: "Summary only",
  skip: "Skip",
};

// Replaces the old TriageCard: one line between hairlines with the verdict
// and scores; the chevron expands the reason sentence. Collapsed by default.
export function TriageStrip({ triage }: { triage: Triage }) {
  const [open, setOpen] = useState(false);
  const strong = triage.action === "must_read" || triage.action === "worth_reading";

  return (
    <div className="mt-6 border-y border-border">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full flex-wrap items-center gap-x-5 gap-y-2 py-2.5 text-left text-[0.75rem] text-muted-foreground"
      >
        <span
          className={cx(
            "inline-flex h-6 items-center rounded-full px-2.5 font-medium",
            strong ? "bg-accent text-accent-on" : "border border-border text-foreground"
          )}
        >
          {ACTION_LABELS[triage.action]}
        </span>
        <span>
          <span className="sc">score</span> <b className="font-semibold text-foreground">{triage.score}</b>
        </span>
        <span>{triage.read_time_minutes} min</span>
        <span>
          <span className="sc">density</span> <span className="text-foreground">{triage.density}</span>
        </span>
        <span>
          <span className="sc">originality</span> <span className="text-foreground">{triage.originality}</span>
        </span>
        <CaretDown
          size={14}
          className={cx("ml-auto transition-transform duration-150", open && "rotate-180")}
          aria-hidden
        />
      </button>
      {open && <p className="pb-3 font-serif text-[0.9375rem] leading-relaxed text-foreground">{triage.reason}</p>}
    </div>
  );
}
