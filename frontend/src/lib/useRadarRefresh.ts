"use client";

// Owns the Radar refresh job for the page: starts a run, polls its status
// every second until it finishes, and resumes polling if the page opens while
// a run is already going (e.g. after navigating away and back). Both refresh
// buttons on the page (title row + empty state) share this one state.
import { useCallback, useEffect, useRef, useState } from "react";
import { getRadarRefreshStatus, RadarRefreshJob, startRadarRefresh } from "@/lib/api";

const POLL_MS = 1000;

export function useRadarRefresh(onFinished: (job: RadarRefreshJob) => void) {
  const [job, setJob] = useState<RadarRefreshJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const onFinishedRef = useRef(onFinished);
  useEffect(() => {
    onFinishedRef.current = onFinished;
  }, [onFinished]);

  const stop = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  }, []);

  const poll = useCallback(() => {
    stop();
    timer.current = setTimeout(async () => {
      try {
        const next = await getRadarRefreshStatus();
        setJob(next);
        if (next?.status === "running") poll();
        else if (next) onFinishedRef.current(next);
      } catch (err) {
        // Transient network blip: keep polling rather than losing the run.
        setError(err instanceof Error ? err.message : "Lost contact with the refresh");
        poll();
      }
    }, POLL_MS);
  }, [stop]);

  // Resume a run that was already going when the page opened. A finished run
  // from earlier isn't shown again.
  useEffect(() => {
    getRadarRefreshStatus()
      .then((current) => {
        if (current?.status === "running") {
          setJob(current);
          poll();
        }
      })
      .catch(() => {});
    return stop;
  }, [poll, stop]);

  const start = useCallback(async () => {
    setError(null);
    try {
      const started = await startRadarRefresh();
      setJob(started);
      if (started.status === "running") poll();
      else onFinishedRef.current(started);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to refresh");
    }
  }, [poll]);

  const dismiss = useCallback(() => setJob(null), []);

  return { job, running: job?.status === "running", error, start, dismiss };
}
