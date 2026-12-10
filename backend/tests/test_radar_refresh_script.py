import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.radar_store.store import (
    delete_feed_source,
    init_db,
    insert_feed_source,
    list_feed_sources,
    radar_db_path,
    update_feed_source,
    update_feed_source_fetch_status,
)
from scripts import radar_refresh


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    for source in list_feed_sources(db_path):
        delete_feed_source(db_path, source["id"])
    return db_path


def _source(db_path: Path, source_id: str, status: str | None = None, fetched_at: datetime | None = None):
    insert_feed_source(db_path, source_id, source_id, f"https://{source_id}.example.com/rss", "2026-12-01T00:00:00+00:00")
    if status:
        update_feed_source_fetch_status(
            db_path, source_id, status=status, error=None, fetched_at=fetched_at.isoformat() if fetched_at else None,
        )


def test_sources_not_refreshed_today_lists_only_the_stale_ones(tmp_path: Path, db_path: Path):
    now = datetime.now(timezone.utc)
    _source(db_path, "fresh", "ok", now)
    _source(db_path, "yesterday", "ok", now - timedelta(days=1))
    _source(db_path, "never")
    # An error today leaves last_fetched_at at its last success (today here),
    # but the latest attempt failed, so it still needs a retry.
    _source(db_path, "failed", "ok", now)
    update_feed_source_fetch_status(db_path, "failed", status="error", error="Broken pipe")
    _source(db_path, "off", "ok", now - timedelta(days=3))
    update_feed_source(db_path, "off", enabled=False)

    assert radar_refresh.sources_not_refreshed_today(tmp_path) == {"yesterday", "never", "failed"}


def test_catch_up_does_nothing_once_every_source_refreshed_today(db_path: Path, monkeypatch):
    _source(db_path, "fresh", "ok", datetime.now(timezone.utc))
    monkeypatch.setattr(radar_refresh, "refresh_radar", lambda *a, **k: pytest.fail("should not refresh"))

    assert radar_refresh.main(["--catch-up", "0"]) == 0


def _clock_at(monkeypatch, hour: int):
    real = datetime

    class _Clock(real):
        @classmethod
        def now(cls, tz=None):
            return real.now(tz).replace(hour=hour)

    monkeypatch.setattr(radar_refresh, "datetime", _Clock)


def test_catch_up_does_nothing_before_its_hour(db_path: Path, monkeypatch):
    _source(db_path, "never")
    _clock_at(monkeypatch, 7)
    monkeypatch.setattr(radar_refresh, "refresh_radar", lambda *a, **k: pytest.fail("should not refresh"))

    assert radar_refresh.main(["--catch-up", "8"]) == 0


def test_catch_up_refreshes_only_the_stale_sources(db_path: Path, monkeypatch):
    (db_path.parent.parent / "config.json").write_text(json.dumps({
        "strategy": "api-key", "provider": "anthropic", "api_key": "k", "embeddings_api_key": "e",
    }))
    _source(db_path, "fresh", "ok", datetime.now(timezone.utc))
    _source(db_path, "stale", "ok", datetime.now(timezone.utc) - timedelta(days=1))
    calls = []
    monkeypatch.setattr(radar_refresh, "refresh_radar", lambda *a, **k: calls.append(k["source_ids"]) or {})

    assert radar_refresh.main(["--catch-up", "0"]) == 0
    assert calls == [{"stale"}]


def test_catch_up_rejects_an_hour_outside_the_day(db_path: Path):
    with pytest.raises(SystemExit):
        radar_refresh.main(["--catch-up", "24"])
