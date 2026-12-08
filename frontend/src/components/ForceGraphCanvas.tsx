"use client";

// Thin wrapper so the force graph's imperative methods (zoom, centerAt) reach
// ConceptGraphView through a plain prop: next/dynamic, which we need because
// react-force-graph-2d touches `window` at import time, does not forward refs.
import type { MutableRefObject } from "react";
import ForceGraph2D, { ForceGraphMethods, ForceGraphProps } from "react-force-graph-2d";

export type GraphCanvasMethods = ForceGraphMethods;

export default function ForceGraphCanvas({
  fgRef,
  ...props
}: ForceGraphProps & { fgRef: MutableRefObject<GraphCanvasMethods | undefined> }) {
  return <ForceGraph2D ref={fgRef} {...props} />;
}
