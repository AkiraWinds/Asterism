"use client";

// Feed source list for the Radar right column. The list itself is owned by the
// Radar page (the feed needs source names for each item's meta line and the
// title row needs the latest fetch time); add/delete live here and hand the
// reloaded list back up. Adding takes one RSS URL (or gmail:Label); the name
// defaults to the URL's host since the backend requires one. A gmail:Label
// source has no host, so it falls back to the full value.
import { Dispatch, SetStateAction, useState } from "react";
import { X } from "@phosphor-icons/react";
import { addFeedSource, deleteFeedSource, listFeedSources, FeedSource } from "@/lib/api";
import { SectionLabel, UnderlineInput } from "./ui";
import { relativeTime } from "@/lib/relativeTime";

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "") || url;
  } catch {
    return url;
  }
}

export function RadarFeedSources({
  sources,
  onSourcesChange,
}: {
  sources: FeedSource[];
  onSourcesChange: Dispatch<SetStateAction<FeedSource[]>>;
}) {
  const [sourceUrl, setSourceUrl] = useState("");
  const [sourceError, setSourceError] = useState<string | null>(null);

  async function handleAddSource(e: React.FormEvent) {
    e.preventDefault();
    const url = sourceUrl.trim();
    if (!url) return;
    setSourceError(null);
    try {
      await addFeedSource(hostOf(url), url);
      setSourceUrl("");
      onSourcesChange(await listFeedSources());
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Failed to add source");
    }
  }

  async function handleDeleteSource(id: string) {
    setSourceError(null);
    try {
      await deleteFeedSource(id);
      onSourcesChange(await listFeedSources());
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Failed to delete source");
    }
  }

  return (
    <section>
      <SectionLabel>feed sources</SectionLabel>
      <ul className="mt-2 divide-y divide-border">
        {sources.map((s) => {
          const failed = s.last_fetch_status === "error";
          return (
            <li key={s.id} className="group flex items-start gap-2 py-2.5">
              <div className="min-w-0 flex-1">
                <p className={`truncate font-serif text-[0.9375rem] ${s.enabled ? "text-foreground" : "text-muted-foreground"}`}>
                  {s.name}
                </p>
                <p className={`truncate text-[0.6875rem] ${failed ? "text-destructive/80" : "text-muted-foreground/80"}`}>
                  {failed
                    ? s.last_fetch_error || "Fetch failed"
                    : s.last_fetched_at
                      ? `fetched ${relativeTime(s.last_fetched_at)}`
                      : s.enabled
                        ? "not fetched yet"
                        : "disabled"}
                </p>
              </div>
              <button
                type="button"
                onClick={() => handleDeleteSource(s.id)}
                aria-label={`Delete ${s.name}`}
                className="mt-1 shrink-0 text-muted-foreground opacity-0 transition-opacity duration-150 hover:text-destructive focus-visible:opacity-100 group-hover:opacity-100"
              >
                <X size={12} />
              </button>
            </li>
          );
        })}
      </ul>
      <form onSubmit={handleAddSource} className="mt-2">
        <UnderlineInput
          value={sourceUrl}
          onChange={(e) => setSourceUrl(e.target.value)}
          placeholder="Add RSS URL or gmail:Label…"
          type="url"
          aria-label="Add RSS URL or Gmail label"
        />
      </form>
      {sourceError && <p className="mt-2 text-[0.75rem] text-destructive/80">{sourceError}</p>}
    </section>
  );
}
