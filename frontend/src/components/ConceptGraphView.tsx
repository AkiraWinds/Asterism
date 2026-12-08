"use client";

// Constellation canvas for the Concept Graph page (handoff 5.2). The page owns
// the graph data and the selection; this component only draws. Concepts are
// filled ink dots, sources hollow muted rings, wiki nodes hidden. Selecting a
// node turns it indigo with a soft ring and fades everything that isn't a
// direct neighbour. Edges are styled by their real relation type.
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import dynamic from "next/dynamic";
import { Minus, Plus } from "@phosphor-icons/react";
import { GraphData } from "@/lib/api";
import type { GraphCanvasMethods } from "./ForceGraphCanvas";
import { GRAPH_PALETTE, GraphColors, radiusFor, withAlpha } from "@/lib/graphPalette";
import { FloatCard } from "./ui";

// react-force-graph-2d touches `window` at module load time, so it must be
// loaded client-side only (Next.js SSR would otherwise crash on import).
const ForceGraphCanvas = dynamic(() => import("./ForceGraphCanvas"), { ssr: false });

const DARK_QUERY = "(prefers-color-scheme: dark)";
function subscribeDarkMode(onChange: () => void) {
  const mql = window.matchMedia(DARK_QUERY);
  mql.addEventListener("change", onChange);
  return () => mql.removeEventListener("change", onChange);
}

// Canvas `font` can't resolve CSS variables, so read the serif family the page
// actually loaded (next/font gives it a hashed name) the first time we paint.
let serifFamilyCache: string | null = null;
function serifFamily(): string {
  if (serifFamilyCache === null) {
    const probe = document.createElement("span");
    probe.className = "font-serif";
    document.body.appendChild(probe);
    serifFamilyCache = getComputedStyle(probe).fontFamily || "Georgia, serif";
    probe.remove();
  }
  return serifFamilyCache;
}

// Labels show for nodes at/above this degree, or for everything once zoomed in.
const LABEL_DEGREE = 3;
const LABEL_ZOOM = 2.2;

type DrawNode = {
  id: string;
  name: string;
  kind: "concept" | "source" | "wiki";
  degree: number;
  x?: number;
  y?: number;
};
type DrawLink = {
  source: string | DrawNode;
  target: string | DrawNode;
  kind: GraphData["edges"][number]["kind"];
  type: GraphData["edges"][number]["type"];
};

const endId = (end: string | DrawNode) => (typeof end === "string" ? end : end.id);

export function ConceptGraphView({
  graph,
  selectedId,
  focusId,
  onSelectNode,
}: {
  graph: GraphData;
  selectedId: string | null;
  /** Search hit: centred and highlighted like a selection, without selecting. */
  focusId?: string | null;
  onSelectNode: (node: GraphData["nodes"][number] | null) => void;
}) {
  const fgRef = useRef<GraphCanvasMethods | undefined>(undefined);
  // ForceGraph2D defaults to window.innerWidth/innerHeight with no
  // auto-resize, which overflows its column and steals pointer events from
  // the side panel. Measure the wrapper ourselves and pass explicit sizes.
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [dimensions, setDimensions] = useState({ width: 0, height: 0 });
  // The canvas can't inherit CSS tokens and theme is purely OS-driven via
  // prefers-color-scheme, so mirror that media query here.
  const isDark = useSyncExternalStore(subscribeDarkMode, () => window.matchMedia(DARK_QUERY).matches, () => false);
  // Fit the constellation to the canvas once the layout first settles.
  const fittedRef = useRef(false);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    // ResizeObserver also reports the initial size as soon as it observes.
    const observer = new ResizeObserver(() => setDimensions({ width: el.clientWidth, height: el.clientHeight }));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Memoized on `graph` only: a new graphData reference restarts the force
  // simulation, which would visibly jump on every click/resize.
  const graphData = useMemo(() => {
    const visible = graph.nodes.filter((n) => n.kind !== "wiki");
    const ids = new Set(visible.map((n) => n.id));
    const links: DrawLink[] = graph.edges
      .filter((e) => ids.has(e.from_id) && ids.has(e.to_id))
      .map((e) => ({ source: e.from_id, target: e.to_id, kind: e.kind, type: e.type }));
    const degree = new Map<string, number>();
    for (const l of links) {
      degree.set(l.source as string, (degree.get(l.source as string) ?? 0) + 1);
      degree.set(l.target as string, (degree.get(l.target as string) ?? 0) + 1);
    }
    const nodes: DrawNode[] = visible.map((n) => ({
      id: n.id,
      name: n.term,
      kind: n.kind,
      degree: degree.get(n.id) ?? 0,
    }));
    return { nodes, links };
  }, [graph]);

  const activeId = selectedId ?? focusId ?? null;

  const neighbours = useMemo(() => {
    const set = new Set<string>();
    if (!activeId) return set;
    for (const l of graphData.links) {
      const a = endId(l.source);
      const b = endId(l.target);
      if (a === activeId) set.add(b);
      if (b === activeId) set.add(a);
    }
    return set;
  }, [activeId, graphData]);

  // Centre on a search hit (or a selection made from the list/side panel).
  useEffect(() => {
    if (!activeId) return;
    const n = graphData.nodes.find((d) => d.id === activeId);
    if (n?.x !== undefined && n.y !== undefined) fgRef.current?.centerAt(n.x, n.y, 400);
  }, [activeId, graphData]);

  const c: GraphColors = isDark ? GRAPH_PALETTE.dark : GRAPH_PALETTE.light;

  function drawNode(raw: object, ctx: CanvasRenderingContext2D, scale: number) {
    const n = raw as DrawNode;
    if (n.x === undefined || n.y === undefined) return;
    const isActive = n.id === activeId;
    const isNeighbour = neighbours.has(n.id);
    const faded = activeId !== null && !isActive && !isNeighbour;
    // radiusFor() is in screen px; keep dots near that size at any zoom
    // (growing at most 1.5× when zoomed in) instead of scaling with the canvas.
    const px = (r0: number) => (r0 * Math.min(scale, 1.5)) / scale;
    const r = px(radiusFor(n.degree) * (isActive ? 1.6 : 1));
    ctx.save();
    ctx.globalAlpha = faded ? 0.35 : 1;

    if (isActive) {
      ctx.beginPath();
      ctx.arc(n.x, n.y, r + 13 / scale, 0, 2 * Math.PI);
      ctx.fillStyle = withAlpha(c.accent, 0.08);
      ctx.strokeStyle = withAlpha(c.accent, 0.25);
      ctx.lineWidth = 1 / scale;
      ctx.fill();
      ctx.stroke();
    }

    ctx.beginPath();
    ctx.arc(n.x, n.y, r, 0, 2 * Math.PI);
    if (n.kind === "source" && !isActive) {
      ctx.fillStyle = c.paper;
      ctx.fill();
      ctx.strokeStyle = faded ? c.muted : c.muted;
      ctx.lineWidth = 1 / scale;
      ctx.stroke();
    } else {
      ctx.fillStyle = isActive ? c.accent : faded ? c.muted : c.ink;
      ctx.fill();
    }

    const showLabel = isActive || isNeighbour || n.degree >= LABEL_DEGREE || scale >= LABEL_ZOOM;
    if (showLabel && n.kind === "concept") {
      const fontPx = isActive ? 20 : Math.min(14, Math.max(12, 11 + scale));
      ctx.font = `${isActive ? 500 : 400} ${fontPx / scale}px ${serifFamily()}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillStyle = isActive ? c.accent : faded ? c.muted : c.ink;
      // Small caps look: lowercase, letter-spaced.
      const label = n.name.toLowerCase();
      if ("letterSpacing" in ctx) (ctx as CanvasRenderingContext2D & { letterSpacing: string }).letterSpacing = `${0.06 * (fontPx / scale)}px`;
      ctx.fillText(label, n.x, n.y + r + (isActive ? 15 : 4) / scale);
    } else if (n.kind === "source" && (isActive || isNeighbour)) {
      // Sources stay unlabeled until they're part of the selection, so the
      // canvas isn't covered in article titles.
      const fontPx = 12;
      ctx.font = `italic 400 ${fontPx / scale}px ${serifFamily()}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillStyle = c.muted;
      const label = n.name.length > 40 ? `${n.name.slice(0, 39).trimEnd()}…` : n.name;
      ctx.fillText(label, n.x, n.y + r + 4 / scale);
    }
    ctx.restore();
  }

  function paintPointer(raw: object, color: string, ctx: CanvasRenderingContext2D, scale: number) {
    const n = raw as DrawNode;
    if (n.x === undefined || n.y === undefined) return;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(n.x, n.y, (radiusFor(n.degree) * Math.min(scale, 1.5) + 4) / scale, 0, 2 * Math.PI);
    ctx.fill();
  }

  function linkTouchesActive(l: DrawLink) {
    return activeId !== null && (endId(l.source) === activeId || endId(l.target) === activeId);
  }

  function linkColor(raw: object) {
    const l = raw as DrawLink;
    const dim = activeId !== null && !linkTouchesActive(l);
    if (l.kind === "source_link" || l.kind !== "concept_relation") return withAlpha(c.muted, dim ? 0.1 : 0.35);
    const base = l.type === "contradicts" ? c.accent : c.ink;
    return withAlpha(base, dim ? 0.18 : l.type === "related" ? 0.55 : 0.7);
  }

  function linkWidth(raw: object) {
    const l = raw as DrawLink;
    if (l.kind !== "concept_relation") return 0.6;
    return l.type === "contradicts" ? 1.1 : 0.9;
  }

  function linkDash(raw: object): number[] | null {
    const l = raw as DrawLink;
    if (l.kind !== "concept_relation") return null;
    if (l.type === "extends") return [1, 4];
    if (l.type === "contradicts") return [6, 4];
    return null;
  }

  function zoomBy(factor: number) {
    const fg = fgRef.current;
    if (!fg) return;
    fg.zoom(fg.zoom() * factor, 250);
  }

  return (
    <div ref={containerRef} className="relative h-full w-full overflow-hidden">
      {graphData.nodes.length === 0 ? (
        <p className="p-8 font-serif italic text-muted-foreground">
          No concepts yet — save a highlight from a source to start building the graph.
        </p>
      ) : (
        dimensions.width > 0 &&
        dimensions.height > 0 && (
          <ForceGraphCanvas
            fgRef={fgRef}
            width={dimensions.width}
            height={dimensions.height}
            graphData={graphData}
            backgroundColor="rgba(0,0,0,0)"
            nodeLabel={() => ""}
            nodeCanvasObject={drawNode}
            nodePointerAreaPaint={paintPointer}
            linkColor={linkColor}
            linkWidth={linkWidth}
            linkLineDash={linkDash}
            linkLabel={(raw) => {
              const l = raw as DrawLink;
              return l.kind === "concept_relation" && l.type ? l.type : "";
            }}
            onNodeClick={(raw) => {
              const id = String((raw as DrawNode).id);
              onSelectNode(graph.nodes.find((n) => n.id === id) ?? null);
            }}
            onBackgroundClick={() => onSelectNode(null)}
            cooldownTicks={120}
            onEngineStop={() => {
              if (fittedRef.current) return;
              fittedRef.current = true;
              fgRef.current?.zoomToFit(400, 80);
            }}
          />
        )
      )}

      {graphData.nodes.length > 0 && (
        <>
          <div className="pointer-events-none absolute bottom-6 left-8 flex items-center gap-6 text-[0.71875rem] text-muted-foreground">
            <span className="flex items-center gap-1.5">
              {[3, 5, 8].map((r) => (
                <span
                  key={r}
                  className="inline-block rounded-full bg-foreground"
                  style={{ width: r * 1.5, height: r * 1.5 }}
                />
              ))}
              <span className="ml-1">connections</span>
            </span>
            <LegendLine label="related" className="border-t-[0.9px] border-solid border-foreground/60" />
            <LegendLine label="extends" className="border-t-2 border-dotted border-foreground/70" />
            <LegendLine label="contradicts" className="border-t-[1.1px] border-dashed border-accent" />
            {/* Faint source→concept lines are provenance, not connections — the counts don't include them. */}
            <span className="flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-full border border-muted-foreground" />
              source
            </span>
            <LegendLine label="drawn from" className="border-t-[0.9px] border-solid border-muted-foreground/40" />
          </div>
          <FloatCard className="absolute bottom-6 right-6 flex flex-col overflow-hidden">
            <button
              type="button"
              aria-label="Zoom in"
              onClick={() => zoomBy(1.4)}
              className="flex h-9 w-9 items-center justify-center text-muted-foreground transition-colors duration-150 hover:text-foreground"
            >
              <Plus size={14} />
            </button>
            <span className="h-px bg-border" />
            <button
              type="button"
              aria-label="Zoom out"
              onClick={() => zoomBy(1 / 1.4)}
              className="flex h-9 w-9 items-center justify-center text-muted-foreground transition-colors duration-150 hover:text-foreground"
            >
              <Minus size={14} />
            </button>
          </FloatCard>
        </>
      )}
    </div>
  );
}

function LegendLine({ label, className }: { label: string; className: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={`inline-block w-5 ${className}`} />
      {label}
    </span>
  );
}
