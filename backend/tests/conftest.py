import pytest


@pytest.fixture(autouse=True)
def background_analysis_calls(monkeypatch):
    """Adding a source schedules analyze-on-ingest as a background task, which
    TestClient runs before returning. Record those calls instead of running
    them, so endpoint tests never reach a real provider; tests of the
    analysis itself call app.analysis.runner directly."""
    calls: list[str] = []

    def record(data_root, source_id):
        calls.append(source_id)

    monkeypatch.setattr("app.routers.sources.analyze_in_background", record)
    monkeypatch.setattr("app.routers.radar.analyze_in_background", record)
    return calls
