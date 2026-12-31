"use client";

import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { WikiPage, getWikiPageBySlug } from "@/lib/api";
import { makeWikiLinkComponents } from "./wikiLinks";

// Renders a wiki/aspect node that was clicked directly in the graph (rather
// than reached via a concept's aspect list) — fetched by slug since a
// directly-clicked node's id carries the slug, not a concept id. Mirrors the
// fetch-by-slug pattern in GraphNodePanel's openAspect.
export function DirectWikiNodeView({ slug, term }: { slug: string; term: string }) {
  const [page, setPage] = useState<WikiPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // A "Related concepts" link inside this page's own body can point at yet
  // another wiki page — swap it in here rather than trying to navigate, the
  // same idea as GraphNodePanel's activeAspect, just scoped locally
  // since a directly-clicked wiki node has no separate "overview" to return
  // to other than the page it originally loaded.
  const [linkedPage, setLinkedPage] = useState<WikiPage | null>(null);
  const [linkedLoading, setLinkedLoading] = useState(false);
  const [linkedError, setLinkedError] = useState<string | null>(null);

  // Keyed by slug at the call site, so a different page remounts with fresh state.
  useEffect(() => {
    let stale = false;
    getWikiPageBySlug(slug)
      .then((result) => {
        if (!stale) setPage(result);
      })
      .catch((err) => {
        if (!stale) setError(err instanceof Error ? err.message : "Failed to load wiki page");
      })
      .finally(() => {
        if (!stale) setLoading(false);
      });
    return () => {
      stale = true;
    };
  }, [slug]);

  // Deliberately ref-free (like GraphNodePanel's openAspect): two related-link clicks racing here — click
  // link A, then link B before A resolves — could show A's content last if
  // it resolves after B. An acceptable rare edge case for this secondary,
  // already-nested navigation path; not worth the extra state for.
  function openLinkedPage(linkedSlug: string) {
    setLinkedLoading(true);
    setLinkedError(null);
    getWikiPageBySlug(linkedSlug)
      .then((result) => {
        if (result === null) {
          setLinkedError("That page is no longer available.");
          setLinkedPage(null);
          return;
        }
        setLinkedPage(result);
      })
      .catch((err) => {
        setLinkedError(err instanceof Error ? err.message : "Failed to load page");
        setLinkedPage(null);
      })
      .finally(() => setLinkedLoading(false));
  }

  if (loading) return <p className="font-serif italic text-muted-foreground">Loading…</p>;
  if (error) return <p className="text-[0.8125rem] text-destructive/80">Couldn&apos;t load the wiki page: {error}</p>;
  if (page === null) return <p className="font-serif italic text-muted-foreground">This wiki page is no longer available.</p>;

  const shown = linkedPage ?? page;

  return (
    <div>
      {linkedPage && (
        <button
          type="button"
          onClick={() => {
            setLinkedPage(null);
            setLinkedError(null);
          }}
          className="mb-3 text-[0.8125rem] text-muted-foreground hover:text-foreground"
        >
          ← Back to {term}
        </button>
      )}
      {linkedError && <p className="mb-3 text-[0.8125rem] text-destructive/80">{linkedError}</p>}
      {linkedLoading ? (
        <p className="font-serif italic text-muted-foreground">Loading…</p>
      ) : (
        <>
          <h2 className="font-serif text-[1.5rem] font-medium leading-tight text-foreground">{shown.term}</h2>
          {shown.updated_at && (
            <p className="mt-1 text-[0.75rem] text-muted-foreground">Updated {shown.updated_at.slice(0, 10)}</p>
          )}
          <div className="prose prose-paper prose-chat max-w-none mt-4">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={makeWikiLinkComponents(openLinkedPage)}>
              {shown.body}
            </ReactMarkdown>
          </div>
        </>
      )}
    </div>
  );
}
