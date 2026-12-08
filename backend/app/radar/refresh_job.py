"""One background Radar refresh at a time, with live progress + an ETA.

POST /radar/refresh starts `refresh_radar` in a daemon thread and returns
immediately; GET /radar/refresh/status reads the job snapshot below. State is
in-memory (single-process dev server), so a backend restart forgets an
in-flight run — acceptable for a manual refresh button. Finished-run timings
are kept in radar.db's `radar_runs` table so the next run can estimate its
duration before it has measured anything itself.
"""

import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

PHASES = ("fetching", "filtering", "judging", "saving")
# Share of the progress bar each phase covers. Judging (full-content fetch +
# one LLM call per shortlisted item) dominates wall time.
PHASE_WEIGHTS = {"fetching": 0.15, "filtering": 0.10, "judging": 0.70, "saving": 0.05}
HISTORY_SIZE = 5

RunFn = Callable[[Callable[[dict], None]], dict]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- run history (radar.db) -------------------------------------------------

def _init_history(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS radar_runs (
                id TEXT PRIMARY KEY,
                finished_at TEXT NOT NULL,
                duration_seconds REAL NOT NULL,
                judged_count INTEGER NOT NULL,
                judge_seconds REAL NOT NULL
            )"""
        )


def record_run(db_path: Path, duration: float, judged: int, judge_seconds: float) -> None:
    _init_history(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO radar_runs VALUES (?, ?, ?, ?, ?)",
            (uuid.uuid4().hex[:12], _now_iso(), duration, judged, judge_seconds),
        )


def recent_runs(db_path: Path, limit: int = HISTORY_SIZE) -> list[dict]:
    _init_history(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT duration_seconds, judged_count, judge_seconds FROM radar_runs ORDER BY finished_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# --- estimate ------------------------------------------------------------------

def estimate_remaining(
    phase: str,
    done: int,
    total: int,
    elapsed: float,
    phase_elapsed: float,
    history: list[dict],
) -> float | None:
    """Seconds left, or None while there's nothing to base it on.

    While judging with at least one item done: this run's own average time
    per judged item × items left. Before that: the recent runs' average
    duration minus time already spent (and, once the shortlist size is known,
    their average per-item judge time × shortlist size).
    """
    if phase == "saving":
        return 1.0
    if phase == "judging" and done > 0:
        return max(0.0, phase_elapsed / done * (total - done))

    per_item = [r["judge_seconds"] / r["judged_count"] for r in history if r["judged_count"] > 0]
    if phase == "judging" and per_item:
        return (sum(per_item) / len(per_item)) * total
    if history:
        avg = sum(r["duration_seconds"] for r in history) / len(history)
        return max(1.0, avg - elapsed)
    return None


def progress_fraction(phase: str, done: int, total: int) -> float:
    """0–1 across all phases, weighted by PHASE_WEIGHTS."""
    if phase not in PHASE_WEIGHTS:
        return 0.0
    before = sum(PHASE_WEIGHTS[p] for p in PHASES[: PHASES.index(phase)])
    within = (done / total) if total > 0 else 0.0
    return min(1.0, before + PHASE_WEIGHTS[phase] * within)


# --- job -------------------------------------------------------------------

class RadarRefreshJob:
    def __init__(self, db_path: Path, clock: Callable[[], float] = time.monotonic):
        self._db_path = db_path
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict | None = None
        self._started = 0.0
        self._phase_started = 0.0

    def snapshot(self) -> dict | None:
        with self._lock:
            if self._state is None:
                return None
            state = dict(self._state)
            if state["status"] == "running":
                now = self._clock()
                state["elapsed_seconds"] = now - self._started
                history = recent_runs(self._db_path)
                state["eta_seconds"] = estimate_remaining(
                    state["phase"], state["done"], state["total"],
                    now - self._started, now - self._phase_started, history,
                )
            return state

    def is_running(self) -> bool:
        with self._lock:
            return self._state is not None and self._state["status"] == "running"

    def start(self, run: RunFn, background: bool = True) -> dict:
        """Start a run unless one is already going; returns the snapshot either way."""
        with self._lock:
            if self._state is not None and self._state["status"] == "running":
                pass
            else:
                self._started = self._phase_started = self._clock()
                self._state = {
                    "id": uuid.uuid4().hex[:12],
                    "status": "running",
                    "phase": "fetching",
                    "done": 0,
                    "total": 0,
                    "current_label": None,
                    "errors": [],
                    "phase_totals": {},
                    "progress": 0.0,
                    "started_at": _now_iso(),
                    "finished_at": None,
                    "elapsed_seconds": 0.0,
                    "eta_seconds": None,
                    "summary": None,
                    "error": None,
                    "judged_count": 0,
                }
                if background:
                    threading.Thread(target=self._run, args=(run,), daemon=True).start()
                else:
                    self._lock.release()
                    try:
                        self._run(run)
                    finally:
                        self._lock.acquire()
        return self.snapshot()  # type: ignore[return-value]

    def _on_progress(self, event: dict) -> None:
        with self._lock:
            if self._state is None:
                return
            if event["phase"] != self._state["phase"]:
                self._phase_started = self._clock()
            self._state.update(
                phase=event["phase"],
                done=event["done"],
                total=event["total"],
                current_label=event.get("current_label"),
                errors=event.get("errors", []),
                # Kept server-side so a client that (re)opens mid-run can
                # still say what finished steps did.
                phase_totals={**self._state["phase_totals"], event["phase"]: event["total"]},
                progress=progress_fraction(event["phase"], event["done"], event["total"]),
            )
            if event["phase"] == "judging":
                self._state["judged_count"] = event["total"]
                self._state["_judge_seconds"] = self._clock() - self._phase_started

    def _run(self, run: RunFn) -> None:
        try:
            summary = run(self._on_progress)
        except Exception as exc:  # noqa: BLE001 - surface any failure as the job's error
            with self._lock:
                self._state.update(status="error", error=str(exc), finished_at=_now_iso(),
                                   elapsed_seconds=self._clock() - self._started, eta_seconds=None)
            return
        with self._lock:
            duration = self._clock() - self._started
            judged = self._state.get("judged_count", 0)
            judge_seconds = self._state.pop("_judge_seconds", 0.0)
            new_count = sum(int(v.get("new", 0)) for v in summary.values())
            self._state.update(status="done", summary=summary, new_count=new_count, progress=1.0,
                               finished_at=_now_iso(), elapsed_seconds=duration, eta_seconds=0.0)
        try:
            record_run(self._db_path, duration, judged, judge_seconds)
        except sqlite3.Error:
            pass
