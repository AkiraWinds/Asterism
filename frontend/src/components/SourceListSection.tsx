"use client";

import { useState } from "react";
import { X } from "@phosphor-icons/react";
import { SourceSummary } from "@/lib/api";
import { ListRow, Segmented } from "@/components/ui";

function formatRelativeDate(iso: string): string {
  const diffMs = Date.now() - new Date(iso).getTime();
  const days = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo ago`;
  return `${Math.floor(months / 12)}y ago`;
}

type Filter = "to_read" | "read";

// Column 1's list, split into To read / Read by whether read_at is set — see
// the read/unread design in
// docs/superpowers/specs/2026-08-18-unified-reader-layout-design.md. The
// redesign shows one half at a time behind a segmented toggle instead of two
// stacked headings.
//
// Meta line: the handoff asks for "site · N min", but SourceSummary has no
// URL or triage fields yet, so the row shows the added date instead.
export function SourceListSection({
  sources,
  selectedId,
  onSelect,
  onDelete,
}: {
  sources: SourceSummary[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
}) {
  const [filter, setFilter] = useState<Filter>("to_read");
  const toRead = sources.filter((s) => !s.read_at);
  const read = sources.filter((s) => s.read_at);
  const shown = filter === "to_read" ? toRead : read;

  function handleDelete(id: string, title: string) {
    if (!window.confirm(`Delete "${title}"? This can't be undone.`)) return;
    onDelete(id);
  }

  return (
    <div className="flex flex-col gap-2">
      <Segmented
        aria-label="Reading status"
        value={filter}
        onChange={setFilter}
        options={[
          { value: "to_read", label: `To read ${toRead.length}` },
          { value: "read", label: `Read ${read.length}` },
        ]}
        className="self-start"
      />
      {shown.length === 0 ? (
        <p className="py-4 font-serif text-[0.9375rem] italic text-muted-foreground">
          {filter === "to_read" ? "Nothing waiting. Paste a link above." : "Nothing read yet."}
        </p>
      ) : (
        <ul>
          {shown.map((s) => (
            <li key={s.id}>
              <ListRow
                title={s.title}
                meta={
                  s.preview_only ? (
                    <>
                      {formatRelativeDate(s.created_at)} · <span className="text-destructive">Preview only</span>
                    </>
                  ) : (
                    formatRelativeDate(s.created_at)
                  )
                }
                selected={s.id === selectedId}
                onClick={() => onSelect(s.id)}
                trailing={
                  <button
                    type="button"
                    onClick={() => handleDelete(s.id, s.title)}
                    aria-label={`Delete ${s.title}`}
                    className="text-muted-foreground opacity-0 transition-opacity duration-150 hover:text-destructive focus:opacity-100 group-hover:opacity-100"
                  >
                    <X size={14} />
                  </button>
                }
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
