// Which Radar days the reader has opened or folded, kept in localStorage.
// Exposed through useSyncExternalStore so the server render (and the first
// client render) see `{}` and the stored choices arrive without a hydration
// mismatch or a setState-in-effect.
import { useSyncExternalStore } from "react";
import { pruneExpanded } from "./radarDays";

const KEY = "asterism-radar-expanded-days";
const EMPTY: Record<string, boolean> = {};
const listeners = new Set<() => void>();
let cache: Record<string, boolean> | null = null;

function read(): Record<string, boolean> {
  try {
    const raw = window.localStorage.getItem(KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function getSnapshot(): Record<string, boolean> {
  if (cache === null) cache = read();
  return cache;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useExpandedDays(): Record<string, boolean> {
  return useSyncExternalStore(subscribe, getSnapshot, () => EMPTY);
}

export function setDayExpanded(key: string, open: boolean) {
  cache = pruneExpanded({ ...getSnapshot(), [key]: open });
  try {
    window.localStorage.setItem(KEY, JSON.stringify(cache));
  } catch {
    // Storage full or blocked: the choice just won't survive a reload.
  }
  listeners.forEach((l) => l());
}
