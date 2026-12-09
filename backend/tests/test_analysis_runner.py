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
    background = threading.Thread(target=runner.analyze_in_background, args=(tmp_path, record.id))
    background.start()
    assert started.wait(5)

    results = []
    opener = threading.Thread(target=lambda: results.append(runner.analyze_source(tmp_path, record)))
    opener.start()
    time.sleep(0.2)  # let the opener reach the lock while the first run holds it
    release.set()
    background.join(5)
    opener.join(5)

    assert runs == [record.id]
    assert results[0].analyzed_at == "2026-12-09T00:00:00Z"


def test_background_skips_already_analyzed_source(tmp_path: Path, monkeypatch):
    record = create_source(tmp_path, "T", "body")
    runner.write_analysis(tmp_path, record.id, AnalysisResult(analyzed_at="x"))
    monkeypatch.setattr(runner, "_run", lambda *a: (_ for _ in ()).throw(AssertionError("must not run")))

    runner.analyze_in_background(tmp_path, record.id)


def test_background_failure_is_logged_and_leaves_source_retryable(tmp_path: Path):
    # No config.json: a ConfigError the user can only see (and fix) when they
    # open the source, which then retries through POST /analyze.
    record = create_source(tmp_path, "T", "body")

    runner.analyze_in_background(tmp_path, record.id)

    assert read_analysis(tmp_path, record.id) is None
