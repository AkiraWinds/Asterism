"""Tests for the background Radar refresh job: progress, one-run-at-a-time,
ETA math and error status. Pure in-process — no network, no provider."""

import threading

from app.radar.refresh_job import (
    RadarRefreshJob,
    estimate_remaining,
    progress_fraction,
    recent_runs,
)


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_eta_uses_this_runs_average_per_judged_item():
    # 4 of 10 judged in 20s -> 5s/item -> 6 left -> 30s
    assert estimate_remaining("judging", 4, 10, 25.0, 20.0, history=[]) == 30.0


def test_eta_falls_back_to_history_before_judging():
    history = [{"duration_seconds": 60.0, "judged_count": 10, "judge_seconds": 40.0},
               {"duration_seconds": 80.0, "judged_count": 10, "judge_seconds": 60.0}]
    # average 70s total, 10s already spent
    assert estimate_remaining("fetching", 1, 3, 10.0, 10.0, history) == 60.0
    # judging started, nothing judged yet: avg 5s/item × 8 items
    assert estimate_remaining("judging", 0, 8, 12.0, 0.0, history) == 40.0


def test_eta_unknown_on_first_run():
    assert estimate_remaining("fetching", 0, 3, 2.0, 2.0, history=[]) is None


def test_progress_is_weighted_by_phase():
    assert progress_fraction("fetching", 0, 3) == 0.0
    assert abs(progress_fraction("judging", 5, 10) - (0.15 + 0.10 + 0.35)) < 1e-9
    assert progress_fraction("saving", 1, 1) == 1.0


def test_job_reports_progress_and_records_history(tmp_path):
    db = tmp_path / "radar.db"
    clock = FakeClock()
    job = RadarRefreshJob(db, clock=clock)

    def run(on_progress):
        on_progress({"phase": "fetching", "done": 0, "total": 2, "current_label": "A", "errors": []})
        clock.t = 2
        on_progress({"phase": "judging", "done": 0, "total": 4, "current_label": "A — x", "errors": ["B: 404"]})
        clock.t = 10
        on_progress({"phase": "judging", "done": 4, "total": 4, "current_label": None, "errors": ["B: 404"]})
        return {"A": {"fetched": 5, "new": 3, "error": None}, "B": {"fetched": 0, "new": 0, "error": "404"}}

    snap = job.start(run, background=False)
    assert snap["status"] == "done"
    assert snap["new_count"] == 3
    assert snap["errors"] == ["B: 404"]
    assert snap["progress"] == 1.0
    assert snap["phase_totals"] == {"fetching": 2, "judging": 4}
    runs = recent_runs(db)
    assert len(runs) == 1 and runs[0]["judged_count"] == 4 and runs[0]["duration_seconds"] == 10


def test_only_one_run_at_a_time(tmp_path):
    job = RadarRefreshJob(tmp_path / "radar.db")
    release = threading.Event()
    calls = []

    def run(on_progress):
        calls.append(1)
        release.wait(5)
        return {}

    first = job.start(run)
    second = job.start(run)
    assert first["id"] == second["id"]
    assert second["status"] == "running"
    release.set()
    assert len(calls) == 1


def test_failed_run_reports_error(tmp_path):
    job = RadarRefreshJob(tmp_path / "radar.db")

    def run(on_progress):
        raise RuntimeError("provider down")

    snap = job.start(run, background=False)
    assert snap["status"] == "error"
    assert snap["error"] == "provider down"
