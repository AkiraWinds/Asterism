"use client";

// Owns the Radar refresh job for the page: starts a run, polls its status
// every second until it finishes, and resumes polling if the page opens while
// a run is already going (e.g. after navigating away and back). Both refresh
// buttons on the page (title row + empty state) share this one state.
import { useCallback, useEffect, useRef, useState } from "react";
import { getRadarRefreshStatus, RadarRefreshJob, startRadarRefresh } from "@/lib/api";

const POLL_MS = 1000;

/** A job snapshot plus when this client received it (anchors the live elapsed timer). */
export type TrackedRadarRefreshJob = RadarRefreshJob & { receivedAt: number };

const track = (job: RadarRefreshJob): TrackedRadarRefreshJob => ({ ...job, receivedAt: Date.now() });
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function useRadarRefresh(onFinished: (job: RadarRefreshJob) => void) {
  const [job, setJob] = useState<TrackedRadarRefreshJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Each follow() loop owns one id; bumping it (stop, a newer follow, unmount) ends the old loop.
  const loopId = useRef(0);
  const onFinishedRef = useRef(onFinished);
  useEffect(() => {
    onFinishedRef.current = onFinished;
  }, [onFinished]);

  const stop = useCallback(() => {
    loopId.current += 1;
  }, []);

  // Poll the running job until it finishes.
  const follow = useCallback(async () => {
    const id = ++loopId.current;
    while (true) {
      await sleep(POLL_MS);
      if (loopId.current !== id) return;
      try {
        const next = await getRadarRefreshStatus();
        if (loopId.current !== id) return;
        setJob(next && track(next));
        if (next?.status === "running") continue;
        if (next) onFinishedRef.current(next);
        return;
      } catch (err) {
        // Transient network blip: keep polling rather than losing the run.
        setError(err instanceof Error ? err.message : "Lost contact with the refresh");
      }
    }
  }, []);

  // Resume a run that was already going when the page opened. A finished run
  // from earlier isn't shown again.
  useEffect(() => {
    getRadarRefreshStatus()
      .then((current) => {
        if (current?.status === "running") {
          setJob(track(current));
          follow();
        }
      })
      .catch(() => {});
    return stop;
  }, [follow, stop]);

  const start = useCallback(async () => {
    setError(null);
    try {
      const started = await startRadarRefresh();
      setJob(track(started));
      if (started.status === "running") follow();
      else onFinishedRef.current(started);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to refresh");
    }
  }, [follow]);

  const dismiss = useCallback(() => setJob(null), []);

  return { job, running: job?.status === "running", error, start, dismiss };
}
