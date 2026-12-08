"use client";

// Wiki reader (handoff 5.4): A–Z index · article · right rail. The wiki API
// only reads one page at a time, so the index, connection counts, sources and
// related concepts are all derived from getGraph(): every compiled page shows
// up there as a `wiki:<slug>` node linked to its concept by a wiki_link edge
// (aspect pages hang off their overview page via aspect_link).
// With no slug (/wiki) this opens the most connected page, or an intro with
// "Compile now" when nothing is compiled yet.
import { ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { MagnifyingGlass } from "@phosphor-icons/react";
import {
  compileWiki,
  getGraph,
  getWikiPageBySlug,
  GraphData,
  GraphViewNode,
  WIKI_MIN_SOURCES,
  WikiCompileSummary,
  WikiPage,
} from "@/lib/api";
import { PageTitleRow } from "./PageTitleRow";
import { Button, Chip, SectionLabel, Star, UnderlineInput } from "./ui";
import { cx } from "./ui/cx";

type IndexEntry = { slug: string; term: string; conceptId: string | null; degree: number };

const slugOf = (wikiNodeId: string) => wikiNodeId.replace(/^wiki:/, "");

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso.slice(0, 10)
    : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

// Wiki markdown links other pages as "./{slug}.md" (backend/app/wiki/render.py).
function relativeWikiSlug(href?: string): string | null {
  if (!href) return null;
  const match = href.match(/^\.?\/?([\w-]+)\.md$/);
  return match ? match[1] : null;
}

const markdownComponents = {
  a: ({ href, children }: { href?: string; children?: ReactNode }) => {
    const slug = relativeWikiSlug(href);
    if (slug) return <Link href={`/wiki/${slug}`}>{children}</Link>;
    if (href?.startsWith("/")) return <Link href={href}>{children}</Link>;
    return (
      <a href={href} target="_blank" rel="noreferrer">
        {children}
      </a>
    );
  },
};

export function WikiView({ slug }: { slug: string | null }) {
  const router = useRouter();
  const [graph, setGraph] = useState<GraphData | null>(null);
  const [graphError, setGraphError] = useState<string | null>(null);
  // The last page fetch result, tagged with the slug it was for: anything
  // about the current slug is derived from it below, so switching pages needs
  // no state reset.
  const [fetched, setFetched] = useState<{ slug: string; page: WikiPage | null; error: string | null } | null>(null);
  const [query, setQuery] = useState("");
  const [compiling, setCompiling] = useState(false);
  const [compileError, setCompileError] = useState<string | null>(null);
  const [compiled, setCompiled] = useState<WikiCompileSummary | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let stale = false;
    getGraph()
      .then((g) => !stale && setGraph(g))
      .catch((err) => !stale && setGraphError(err instanceof Error ? err.message : "Failed to load wiki index"));
    return () => {
      stale = true;
    };
  }, [version]);

  useEffect(() => {
    if (!slug) return;
    let stale = false;
    getWikiPageBySlug(slug)
      .then((p) => !stale && setFetched({ slug, page: p, error: null }))
      .catch((err) =>
        !stale && setFetched({ slug, page: null, error: err instanceof Error ? err.message : "Failed to load wiki page" }),
      );
    return () => {
      stale = true;
    };
  }, [slug, version]);
  const current = slug !== null && fetched?.slug === slug ? fetched : null;
  const page = current?.page ?? null;
  const pageError = current?.error ?? null;
  const pageMissing = current !== null && current.page === null && current.error === null;
  const pageLoading = slug !== null && current === null;

  const derived = useMemo(() => {
    if (!graph) return null;
    const byId = new Map(graph.nodes.map((n) => [n.id, n]));
    const degree = new Map<string, number>();
    const conceptOfWiki = new Map<string, string>();
    const parentOfAspect = new Map<string, string>();
    for (const e of graph.edges) {
      if (e.kind === "concept_relation") {
        degree.set(e.from_id, (degree.get(e.from_id) ?? 0) + 1);
        degree.set(e.to_id, (degree.get(e.to_id) ?? 0) + 1);
      } else if (e.kind === "wiki_link") conceptOfWiki.set(e.to_id, e.from_id);
      else if (e.kind === "aspect_link") parentOfAspect.set(e.to_id, e.from_id);
    }
    const wikiOfConcept = new Map([...conceptOfWiki].map(([w, c]) => [c, slugOf(w)]));
    const entries: IndexEntry[] = graph.nodes
      .filter((n) => n.kind === "wiki" && !n.is_aspect)
      .map((n) => {
        const conceptId = conceptOfWiki.get(n.id) ?? null;
        return { slug: slugOf(n.id), term: n.term, conceptId, degree: conceptId ? (degree.get(conceptId) ?? 0) : 0 };
      })
      .sort((a, b) => a.term.localeCompare(b.term));
    return { byId, degree, conceptOfWiki, parentOfAspect, wikiOfConcept, entries };
  }, [graph]);

  // /wiki with no slug → most connected page.
  useEffect(() => {
    if (slug || !derived || derived.entries.length === 0) return;
    const top = [...derived.entries].sort((a, b) => b.degree - a.degree)[0];
    router.replace(`/wiki/${top.slug}`);
  }, [slug, derived, router]);

  // The concept behind the current page (aspect pages resolve via their overview).
  const concept: GraphViewNode | null = useMemo(() => {
    if (!derived || !slug) return null;
    const wikiId = `wiki:${slug}`;
    const conceptId =
      derived.conceptOfWiki.get(wikiId) ?? derived.conceptOfWiki.get(derived.parentOfAspect.get(wikiId) ?? "");
    return conceptId ? (derived.byId.get(conceptId) ?? null) : null;
  }, [derived, slug]);

  const rail = useMemo(() => {
    const sources: GraphViewNode[] = [];
    const related: { node: GraphViewNode; label: string; slug: string | undefined }[] = [];
    if (!graph || !derived || !concept) return { sources, related };
    for (const e of graph.edges) {
      if (e.from_id !== concept.id && e.to_id !== concept.id) continue;
      const other = derived.byId.get(e.from_id === concept.id ? e.to_id : e.from_id);
      if (!other) continue;
      if (e.kind === "source_link") sources.push(other);
      if (e.kind === "concept_relation")
        related.push({ node: other, label: e.type ?? "related", slug: derived.wikiOfConcept.get(other.id) });
    }
    return { sources, related };
  }, [graph, derived, concept]);

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const map = new Map<string, IndexEntry[]>();
    for (const e of derived?.entries ?? []) {
      if (q && !e.term.toLowerCase().includes(q)) continue;
      const letter = /[a-z]/i.test(e.term[0] ?? "") ? e.term[0].toUpperCase() : "#";
      map.set(letter, [...(map.get(letter) ?? []), e]);
    }
    return [...map.entries()];
  }, [derived, query]);

  const handleCompile = useCallback(async () => {
    setCompiling(true);
    setCompileError(null);
    setCompiled(null);
    try {
      setCompiled(await compileWiki());
      setVersion((v) => v + 1);
    } catch (err) {
      setCompileError(err instanceof Error ? err.message : "Failed to compile wiki");
    } finally {
      setCompiling(false);
    }
  }, []);

  const count = derived?.entries.length ?? 0;
  const meta = derived
    ? [`${count} ${count === 1 ? "page" : "pages"}`, page?.updated_at && `compiled ${formatDate(page.updated_at)}`]
        .filter(Boolean)
        .join(" · ")
    : undefined;

  const empty = derived !== null && count === 0;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageTitleRow title="Wiki" meta={meta}>
        <UnderlineInput
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search pages"
          aria-label="Search pages"
          icon={<MagnifyingGlass size={14} />}
          wrapperClassName="w-[180px]"
        />
        {!empty && (
          <Button variant="secondary" onClick={handleCompile} disabled={compiling}>
            {compiling ? "Compiling…" : "Recompile"}
          </Button>
        )}
      </PageTitleRow>

      {compileError && <p className="px-8 pt-3 text-[0.8125rem] text-destructive/80">{compileError}</p>}
      {compiled && !empty && <p className="px-8 pt-3 text-[0.8125rem] text-muted-foreground">{compileNote(compiled)}</p>}
      {graphError && <p className="px-8 pt-3 text-[0.8125rem] text-destructive/80">{graphError}</p>}

      {empty ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-4 text-center">
          <Star size={14} />
          <p className="font-serif text-[1.25rem] italic text-muted-foreground">No wiki yet. Compile it from your graph.</p>
          {compiled && (
            // A compile that produced nothing: say why instead of looking like nothing happened.
            <p className="max-w-[420px] text-[0.8125rem] text-muted-foreground">
              Nothing qualifies yet — a concept needs at least {WIKI_MIN_SOURCES} linked sources (or to be marked
              golden) before it gets a page.
              {compiled.errors.length > 0 && ` ${compiled.errors.length} ${compiled.errors.length === 1 ? "page" : "pages"} failed to compile.`}
            </p>
          )}
          <Button variant="primary" onClick={handleCompile} disabled={compiling}>
            {compiling ? "Compiling…" : "Compile now"}
          </Button>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1">
          {/* Index */}
          <nav aria-label="Wiki pages" className="w-[260px] shrink-0 overflow-y-auto border-r border-border py-6 pl-8 pr-5">
            {groups.map(([letter, entries]) => (
              <div key={letter} className="mb-5">
                <p className="sc mb-1.5 text-[0.75rem] text-muted-foreground">{letter.toLowerCase()}</p>
                <ul>
                  {entries.map((e) => {
                    const active = e.slug === slug || (concept !== null && e.conceptId === concept.id);
                    return (
                      <li key={e.slug}>
                        <Link
                          href={`/wiki/${e.slug}`}
                          aria-current={active ? "page" : undefined}
                          className={cx(
                            "-ml-3 block border-l-2 py-1 pl-[10px] font-serif text-[0.9375rem] leading-snug transition-colors duration-150",
                            active
                              ? "border-accent font-medium text-accent"
                              : "border-transparent text-foreground hover:text-accent",
                          )}
                        >
                          {e.term}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
            {derived && groups.length === 0 && (
              <p className="font-serif italic text-muted-foreground">No pages match.</p>
            )}
          </nav>

          {/* Article */}
          <main className="min-w-0 flex-1 overflow-y-auto">
            <article className="mx-auto max-w-[40rem] px-8 py-10">
              {(!slug || pageLoading || (!page && !pageMissing && !pageError)) && (
                <p className="font-serif italic text-muted-foreground">Loading…</p>
              )}
              {pageError && <p className="text-[0.8125rem] text-destructive/80">{pageError}</p>}
              {pageMissing && (
                <p className="font-serif text-[1.0625rem] italic text-muted-foreground">
                  This page doesn&apos;t exist (any more).
                </p>
              )}
              {page && !pageLoading && (
                <>
                  <p className="sc text-[0.75rem] text-muted-foreground">concept</p>
                  <h1 className="mt-2 font-serif text-[2.75rem] font-medium leading-[1.08] text-foreground">
                    {page.term}
                  </h1>
                  <p className="mt-3 text-[0.8125rem] text-muted-foreground">
                    {[
                      `${rail.related.length} connections`,
                      `drawn from ${rail.sources.length} ${rail.sources.length === 1 ? "source" : "sources"}`,
                      page.updated_at && `updated ${formatDate(page.updated_at)}`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                  {page.aspects.length > 0 && (
                    <div className="mt-5 flex flex-wrap items-center gap-2">
                      <span className="sc mr-1 text-[0.6875rem] text-muted-foreground">also on this page</span>
                      {page.aspects.map((a) => (
                        <Chip key={a.slug} onClick={() => router.push(`/wiki/${a.slug}`)}>
                          {a.term}
                        </Chip>
                      ))}
                    </div>
                  )}
                  <div className="prose prose-paper prose-wiki mt-8 max-w-none">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                      {page.body}
                    </ReactMarkdown>
                  </div>
                </>
              )}
            </article>
          </main>

          {/* Right rail */}
          <aside className="w-[280px] shrink-0 overflow-y-auto border-l border-border py-6 pl-7 pr-8">
            {rail.sources.length > 0 && (
              <section className="mb-8">
                <SectionLabel>sources</SectionLabel>
                <ol className="mt-2 divide-y divide-border">
                  {rail.sources.map((s, i) => (
                    <li key={s.id} className="flex gap-3 py-2.5">
                      <span className="w-4 shrink-0 pt-0.5 text-right text-[0.6875rem] tabular-nums text-accent">
                        {i + 1}
                      </span>
                      <div className="min-w-0">
                        <p className="font-serif text-[0.9375rem] leading-snug text-foreground">{s.term}</p>
                        <Link
                          href={`/?source=${s.id.replace(/^src_/, "")}`}
                          className="text-[0.75rem] font-medium text-accent hover:text-accent-hover"
                        >
                          Open in reader →
                        </Link>
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            )}
            {rail.related.length > 0 && (
              <section className="mb-8">
                <SectionLabel>related concepts</SectionLabel>
                <ul className="mt-2 divide-y divide-border">
                  {rail.related.map((r) => {
                    const inner = (
                      <>
                        <span
                          className={cx(
                            "sc w-20 shrink-0 text-[0.6875rem]",
                            r.label === "contradicts" ? "text-accent" : "text-muted-foreground",
                          )}
                        >
                          {r.label}
                        </span>
                        <span className="font-serif text-[0.9375rem] text-foreground">{r.node.term}</span>
                      </>
                    );
                    return (
                      <li key={r.node.id}>
                        {r.slug ? (
                          <Link href={`/wiki/${r.slug}`} className="flex items-baseline gap-3 py-2.5 hover:[&>span:last-child]:text-accent">
                            {inner}
                          </Link>
                        ) : (
                          <div className="flex items-baseline gap-3 py-2.5">{inner}</div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </section>
            )}
            {concept && (
              <Link
                href={`/graph?concept=${encodeURIComponent(concept.id)}`}
                className="text-[0.8125rem] font-medium text-accent hover:text-accent-hover"
              >
                View in graph →
              </Link>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}

function compileNote(s: WikiCompileSummary): string {
  const parts = [`${s.pages_new} new`, `${s.pages_updated} updated`];
  if (s.errors.length) parts.push(`${s.errors.length} failed`);
  return `Compiled · ${parts.join(" · ")}`;
}
