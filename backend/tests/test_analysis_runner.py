"""Analyze-on-ingest and the single-flight guard in app/analysis/runner.py."""

import threading
import time
from pathlib import Path

from app.analysis import runner
from app.repositories.source_repository import create_source, read_analysis
from app.schemas.analysis import AnalysisResult


def _config(tmp_path: Path):
    (tmp_path / "config.json").write_text('{"strategy": "api-key", "provider": "anthropic", "api_key": "fake"}')


def test_concurrent_analyze_runs_the_graph_once(tmp_path: Path, monkeypatch):
    # The user opening a just-added article must wait for the background run
    # and reuse its result, not pay for a second analysis.
    _config(tmp_path)
    record = create_source(tmp_path, "T", "body")
    started, release = threading.Event(), threading.Event()
    runs = []

    def slow_run(data_root, rec):
        runs.append(rec.id)
        started.set()
        release.wait(5)
        result = AnalysisResult(analyzed_at="2026-12-09T00:00:00Z")
        runner.write_analysis(data_root, rec.id, result)
        return result

    monkeypatch.setattr(runner, "_run", slow_run)
    background = runner.analyze_in_background(tmp_path, record.id)
    assert started.wait(5)

    results = []
    opener = threading.Thread(target=lambda: results.append(runner.analyze_source(tmp_path, record)))
    opener.start()
    time.sleep(0.2)  # let the opener reach the lock while the first run holds it
    release.set()
    background.result(5)
    opener.join(5)

    assert runs == [record.id]
    assert results[0].analyzed_at == "2026-12-09T00:00:00Z"


def test_background_skips_already_analyzed_source(tmp_path: Path, monkeypatch):
    record = create_source(tmp_path, "T", "body")
    runner.write_analysis(tmp_path, record.id, AnalysisResult(analyzed_at="x"))
    monkeypatch.setattr(runner, "_run", lambda *a: (_ for _ in ()).throw(AssertionError("must not run")))

    runner.analyze_in_background(tmp_path, record.id).result(5)


def test_background_failure_is_logged_and_leaves_source_retryable(tmp_path: Path):
    # No config.json: a ConfigError the user can only see (and fix) when they
    # open the source, which then retries through POST /analyze.
    record = create_source(tmp_path, "T", "body")

    runner.analyze_in_background(tmp_path, record.id).result(5)

    assert read_analysis(tmp_path, record.id) is None


def test_background_analyses_run_one_at_a_time_and_skip_once_opened(tmp_path: Path, monkeypatch):
    # A batch of adds must not fan out into concurrent runs (provider burst,
    # concept-graph dedup race), and a queued job whose source the user
    # already opened and analyzed must not run again when its turn comes.
    _config(tmp_path)
    first, queued = create_source(tmp_path, "A", "a"), create_source(tmp_path, "B", "b")
    release = threading.Event()
    runs = []

    def run(data_root, rec):
        runs.append(rec.id)
        if rec.id == first.id:
            release.wait(5)
        result = AnalysisResult(analyzed_at="x")
        runner.write_analysis(data_root, rec.id, result)
        return result

    monkeypatch.setattr(runner, "_run", run)
    f1 = runner.analyze_in_background(tmp_path, first.id)
    f2 = runner.analyze_in_background(tmp_path, queued.id)
    # The user opens B while it is still queued behind A: it runs right away.
    runner.analyze_source(tmp_path, queued)
    release.set()
    f1.result(5)
    f2.result(5)

    assert sorted(runs) == sorted([first.id, queued.id])  # B ran once, via the open


def test_background_analyses_never_overlap(tmp_path: Path, monkeypatch):
    _config(tmp_path)
    records = [create_source(tmp_path, str(i), str(i)) for i in range(4)]
    active, peak = [0], [0]

    def run(data_root, rec):
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        active[0] -= 1
        result = AnalysisResult(analyzed_at="x")
        runner.write_analysis(data_root, rec.id, result)
        return result

    monkeypatch.setattr(runner, "_run", run)
    for future in [runner.analyze_in_background(tmp_path, r.id) for r in records]:
        future.result(5)

    assert peak[0] == 1
