"use client";

// "Refresh now" control for the Radar title row: triggers a pipeline run across
// all feed sources, then reloads items. The parent page stays the single source
// of truth for `items` (the feed needs the same list), so results go up via
// `onRefreshed`. Errors render as one quiet destructive line (handoff 6).
import { useState } from "react";
import { CircleNotch } from "@phosphor-icons/react";
import { refreshRadar, listRadarItems, RadarItem, RadarRefreshSummary } from "@/lib/api";
import { Button } from "./ui";

interface RadarRefreshBarProps {
  onRefreshed: (items: RadarItem[], summary: RadarRefreshSummary) => void;
  onError: (message: string | null) => void;
  label?: string;
}

export function RadarRefreshBar({ onRefreshed, onError, label = "Refresh now" }: RadarRefreshBarProps) {
  const [refreshing, setRefreshing] = useState(false);

  async function handleRefresh() {
    setRefreshing(true);
    onError(null);
    try {
      const summary = await refreshRadar();
      onRefreshed(await listRadarItems(), summary);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to refresh");
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <Button variant="secondary" onClick={handleRefresh} disabled={refreshing} aria-busy={refreshing}>
      {refreshing && <CircleNotch size={14} className="animate-spin" aria-hidden />}
      {refreshing ? "Refreshing…" : label}
    </Button>
  );
}
