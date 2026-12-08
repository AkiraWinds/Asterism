"use client";

import { SourceSummary } from "@/lib/api";
import { AddSourceBar } from "./AddSourceBar";
import { SourceListSection } from "./SourceListSection";

// Column 1 of the workspace: add-source control + To read / Read list.
// Radar used to be a second tab here; the redesign moved it to its own
// /radar page, so this column is Library only. Left padding (pl-8) lines the
// column up with the nav brand on the 32px gutter.
export function LibraryColumn({
  sources,
  selectedId,
  onSelect,
  onDelete,
  onCreated,
}: {
  sources: SourceSummary[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onCreated: (source: SourceSummary) => void;
}) {
  return (
    <div className="@container flex h-full flex-col overflow-y-auto">
      <div className="relative flex flex-col gap-5 py-6 pl-8 pr-5">
        <AddSourceBar onCreated={onCreated} />
        <SourceListSection sources={sources} selectedId={selectedId} onSelect={onSelect} onDelete={onDelete} />
      </div>
    </div>
  );
}
