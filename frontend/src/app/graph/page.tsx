// frontend/src/app/graph/page.tsx
"use client";

// Concept Graph page (handoff 5.2): full height, title row with counts +
// search + Constellation/List toggle, canvas (or A–Z list) on the left, 340px
// detail panel on the right. The page loads the graph once and shares it with
// the canvas, the review card and the side panel.
import { useEffect, useMemo, useState } from "react";
import { MagnifyingGlass } from "@phosphor-icons/react";
import { ConceptGraphView } from "@/components/ConceptGraphView";
import { ReviewQueuePanel } from "@/components/ReviewQueuePanel";
import { GraphNodePanel } from "@/components/GraphNodePanel";
import { PageTitleRow } from "@/components/PageTitleRow";
import { Segmented, UnderlineInput } from "@/components/ui";
import { GraphData, GraphViewNode, getGraph } from "@/lib/api";

type ViewMode = "constellation" | "list";

export default function GraphPage() {
  // Bumped after a review-queue resolution so the graph refetches — a merge
  // changes node/edge counts.
  const [graphVersion, setGraphVersion] = useState(0);
  const [graph, setGraph] = useState<GraphData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<GraphViewNode | null>(null);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<ViewMode>("constellation");

  useEffect(() => {
    let stale = false;
    getGraph()
      .then((g) => {
        if (!stale) {
          setGraph(g);
          setError(null);
        }
      })
      .catch((err) => {
        if (!stale) setError(err instanceof Error ? err.message : "Failed to load graph");
      });
    return () => {
      stale = true;
    };
  }, [graphVersion]);

  // Deep link from the wiki ("View in graph →"): /graph?concept=<id> selects
  // that concept once the graph has loaded. Read from window.location rather
  // than useSearchParams so the page can stay statically rendered (same
  // approach as the workspace's ?source= deep link).
  const [deepLinkId, setDeepLinkId] = useState<string | null>(null);
  useEffect(() => {
    setDeepLinkId(new URLSearchParams(window.location.search).get("concept"));
  }, []);
  useEffect(() => {
    if (!graph || !deepLinkId) return;
    const node = graph.nodes.find((n) => n.id === deepLinkId);
    if (node) setSelectedNode(node);
    setDeepLinkId(null);
  }, [graph, deepLinkId]);

  const counts = useMemo(() => {
    if (!graph) return null;
    return {
      concepts: graph.nodes.filter((n) => n.kind === "concept").length,
      connections: graph.edges.filter((e) => e.kind === "concept_relation").length,
      sources: graph.nodes.filter((n) => n.kind === "source").length,
    };
  }, [graph]);

  const searchHit = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !graph) return null;
    const concepts = graph.nodes.filter((n) => n.kind === "concept");
    return (
      concepts.find((n) => n.term.toLowerCase().startsWith(q)) ??
      concepts.find((n) => n.term.toLowerCase().includes(q)) ??
      null
    );
  }, [query, graph]);

  // A–Z concepts with connection counts for the List view.
  const conceptRows = useMemo(() => {
    if (!graph) return [];
    const degree = new Map<string, number>();
    for (const e of graph.edges) {
      if (e.kind !== "concept_relation") continue;
      degree.set(e.from_id, (degree.get(e.from_id) ?? 0) + 1);
      degree.set(e.to_id, (degree.get(e.to_id) ?? 0) + 1);
    }
    const q = query.trim().toLowerCase();
    return graph.nodes
      .filter((n) => n.kind === "concept" && (!q || n.term.toLowerCase().includes(q)))
      .map((n) => ({ node: n, degree: degree.get(n.id) ?? 0 }))
      .sort((a, b) => a.node.term.localeCompare(b.node.term));
  }, [graph, query]);

  const meta = counts
    ? `${counts.concepts} concepts · ${counts.connections} connections · ${counts.sources} sources`
    : undefined;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageTitleRow title="Concept Graph" meta={meta}>
        <UnderlineInput
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && searchHit) setSelectedNode(searchHit);
          }}
          placeholder="Search concepts"
          aria-label="Search concepts"
          icon={<MagnifyingGlass size={14} />}
          wrapperClassName="w-[180px]"
        />
        <Segmented<ViewMode>
          aria-label="View"
          value={mode}
          onChange={setMode}
          options={[
            { value: "constellation", label: "Constellation" },
            { value: "list", label: "List" },
          ]}
        />
      </PageTitleRow>

      <div className="flex min-h-0 flex-1">
        <div className="relative min-w-0 flex-1">
          {error && (
            <p className="p-8 text-[0.8125rem] text-destructive/80">Couldn&apos;t load the concept graph: {error}</p>
          )}
          {!error && !graph && <p className="p-8 font-serif italic text-muted-foreground">Loading…</p>}
          {graph && mode === "constellation" && (
            <ConceptGraphView
              graph={graph}
              selectedId={selectedNode?.id ?? null}
              focusId={searchHit?.id ?? null}
              onSelectNode={setSelectedNode}
            />
          )}
          {graph && mode === "list" && (
            <div className="h-full overflow-y-auto px-8 py-4">
              <table className="w-full max-w-[45rem] text-left">
                <thead>
                  <tr className="border-b border-border">
                    <th className="sc py-2 text-[0.6875rem] font-normal text-muted-foreground">concept</th>
                    <th className="sc w-32 py-2 text-right text-[0.6875rem] font-normal text-muted-foreground">
                      connections
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {conceptRows.map(({ node, degree }) => {
                    const selected = node.id === selectedNode?.id;
                    return (
                      <tr
                        key={node.id}
                        onClick={() => setSelectedNode(node)}
                        className="cursor-pointer"
                        aria-selected={selected}
                      >
                        <td
                          className={`py-2.5 font-serif text-[1rem] ${selected ? "font-medium text-accent" : "text-foreground hover:text-accent"}`}
                        >
                          {node.term}
                        </td>
                        <td className="py-2.5 text-right text-[0.8125rem] tabular-nums text-muted-foreground">
                          {degree}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {graph && (
            <ReviewQueuePanel
              nodes={graph.nodes}
              onResolved={() => {
                setGraphVersion((v) => v + 1);
                // A resolved merge may have removed the selected concept.
                setSelectedNode(null);
              }}
            />
          )}
        </div>

        <aside className="w-[340px] shrink-0 overflow-y-auto border-l border-border py-6 pl-7 pr-8">
          <GraphNodePanel node={selectedNode} graph={graph} onSelectNode={setSelectedNode} />
        </aside>
      </div>
    </div>
  );
}
