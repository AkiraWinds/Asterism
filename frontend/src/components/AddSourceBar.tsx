"use client";

import { useState } from "react";
import { Plus } from "@phosphor-icons/react";
import { createSource, SourceSummary } from "@/lib/api";
import { Button, TextAction, UnderlineInput } from "@/components/ui";

type Mode = "link" | "text";

// Pinned add-source control for column 1 of the workspace — condensed from
// the old SourceForm (which navigated to the new source's own page on
// success; that page no longer exists, so this calls onCreated instead and
// lets the parent select it in place). See
// docs/superpowers/specs/2026-08-18-unified-reader-layout-design.md.
//
// Redesign: one boxless underline input ("Paste a URL or text"). Something
// that parses as an http(s) URL is saved as a link on Enter; anything else
// expands into the title + content form so text sources still work.
function looksLikeUrl(value: string): boolean {
  try {
    const u = new URL(value.trim());
    return u.protocol === "http:" || u.protocol === "https:";
  } catch {
    return false;
  }
}

export function AddSourceBar({ onCreated }: { onCreated: (source: SourceSummary) => void }) {
  const [mode, setMode] = useState<Mode>("link");
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function reset() {
    setUrl("");
    setTitle("");
    setContent("");
    setMode("link");
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (mode === "link" && !looksLikeUrl(url)) {
      // Pasted text, not a link: move it into the text form.
      setContent(url);
      setUrl("");
      setMode("text");
      return;
    }
    setSubmitting(true);
    try {
      const source =
        mode === "link" ? await createSource({ url: url.trim() }) : await createSource({ title, content });
      reset();
      onCreated(source);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save source");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-2">
      {mode === "link" ? (
        <UnderlineInput
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder={submitting ? "Saving…" : "Paste a URL or text"}
          aria-label="Paste a URL or text"
          disabled={submitting}
          required
          icon={<Plus size={14} />}
        />
      ) : (
        <>
          <UnderlineInput
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Title"
            aria-label="Title"
            required
            autoFocus
            icon={<Plus size={14} />}
          />
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Content"
            aria-label="Content"
            required
            rows={4}
            className="resize-y border-b border-border bg-transparent py-2 font-serif text-[0.9375rem] text-foreground outline-none placeholder:text-muted-foreground focus:border-accent"
          />
          <div className="flex items-center justify-end gap-3">
            <TextAction muted onClick={reset}>
              Cancel
            </TextAction>
            <Button type="submit" variant="primary" disabled={submitting}>
              {submitting ? "Saving…" : "Save"}
            </Button>
          </div>
        </>
      )}
      {error && <p className="text-[0.75rem] text-destructive">{error}</p>}
    </form>
  );
}
