"use client";

// "Refresh now" button for the Radar page. The run itself (start + status
// polling) lives in useRadarRefresh, owned by the page, so both copies of this
// button (title row + empty state) show the same running state.
import { CircleNotch } from "@phosphor-icons/react";
import { Button } from "./ui";

export function RadarRefreshBar({
  running,
  onStart,
  label = "Refresh now",
}: {
  running: boolean;
  onStart: () => void;
  label?: string;
}) {
  return (
    <Button variant="secondary" onClick={onStart} disabled={running} aria-busy={running}>
      {running && <CircleNotch size={14} className="animate-spin" aria-hidden />}
      {running ? "Refreshing…" : label}
    </Button>
  );
}
