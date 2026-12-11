import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.radar_store.store import init_db, insert_radar_item, radar_db_path

client = TestClient(app)


def _write_config(data_root: Path) -> None:
    data_root.mkdir(parents=True, exist_ok=True)
    (data_root / "config.json").write_text(json.dumps({
        "strategy": "api-key", "provider": "openai", "api_key": "fake", "embeddings_api_key": "fake-embed",
    }))


def test_get_radar_excludes_expired_items(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = radar_db_path(tmp_path)
    init_db(db_path)

    old_created_at = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()
    insert_radar_item(
        db_path, item_id="old", source_id="seed_0", url="https://example.com/old", title="Old", summary="s",
        published_at=None, relevance_score=0.9, quality_score=0.5, reasoning="r", created_at=old_created_at,
    )
    insert_radar_item(
        db_path, item_id="fresh", source_id="seed_0", url="https://example.com/fresh", title="Fresh", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    response = client.get("/radar")

    assert response.status_code == 200
    ids = [i["id"] for i in response.json()["items"]]
    assert ids == ["fresh"]


def test_dismiss_item_marks_status(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    response = client.post("/radar/items/i1/dismiss")

    assert response.status_code == 204
    assert client.get("/radar").json()["items"] == []


def test_add_item_creates_library_source(tmp_path: Path, monkeypatch, background_analysis_calls):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    monkeypatch.setattr("app.routers.radar.fetch_url", lambda url, site_cookies=None: "<html><title>A</title>full body</html>")
    monkeypatch.setattr("app.routers.radar.extract_content", lambda html, url, data_root: "full body")

    response = client.post("/radar/items/i1/add")

    assert response.status_code == 200
    assert client.get("/radar").json()["items"] == []  # no longer 'new'
    # Analysis starts in the background on add, not when the article is opened.
    assert background_analysis_calls == [response.json()["id"]]


def test_dismiss_already_added_item_returns_409(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    monkeypatch.setattr("app.routers.radar.fetch_url", lambda url, site_cookies=None: "<html><title>A</title>full body</html>")
    monkeypatch.setattr("app.routers.radar.extract_content", lambda html, url, data_root: "full body")

    add_response = client.post("/radar/items/i1/add")
    assert add_response.status_code == 200
    added_source_id = add_response.json()["id"]

    dismiss_response = client.post("/radar/items/i1/dismiss")

    assert dismiss_response.status_code == 409

    # The link to the library source it was added as must survive the
    # rejected dismiss attempt.
    from app.radar_store.store import get_radar_item

    item = get_radar_item(db_path, "i1")
    assert item["status"] == "added"
    assert item["added_source_id"] == added_source_id


def test_refresh_endpoint_invokes_pipeline(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    monkeypatch.setattr("app.routers.radar.refresh_radar", lambda data_root, provider, api_key, **_kwargs: {"Some Source": {"fetched": 2, "new": 1, "error": None}})

    # ?wait=true is the blocking path that returns the run summary; the job
    # behind the default background path (202) is tested in
    # test_radar_refresh_job.py.
    response = client.post("/radar/refresh?wait=true")

    assert response.status_code == 200
    assert response.json()["per_source"]["Some Source"]["new"] == 1


def test_refresh_endpoint_runs_in_background_and_reports_status(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    # The router keeps one job per process; give this test its own.
    monkeypatch.setattr("app.routers.radar._refresh_job", None)
    release = threading.Event()

    def fake_refresh(data_root, provider, api_key, on_progress=None, **_kwargs):
        on_progress({"phase": "fetching", "done": 0, "total": 1, "current_label": "Some Source", "errors": []})
        release.wait(5)
        return {"Some Source": {"fetched": 2, "new": 1, "error": None}}

    monkeypatch.setattr("app.routers.radar.refresh_radar", fake_refresh)

    assert client.get("/radar/refresh/status").json() is None

    started = client.post("/radar/refresh")
    assert started.status_code == 202
    assert started.json()["status"] == "running"
    # A second click while a run is going joins it instead of starting another.
    assert client.post("/radar/refresh").json()["id"] == started.json()["id"]
    assert client.get("/radar/refresh/status").json()["status"] == "running"

    release.set()
    deadline = time.monotonic() + 5
    while (status := client.get("/radar/refresh/status").json())["status"] == "running":
        assert time.monotonic() < deadline, "refresh job never finished"
        time.sleep(0.01)

    assert status["status"] == "done"
    assert status["new_count"] == 1
    assert status["summary"]["Some Source"]["new"] == 1
    assert status["phase_totals"]["fetching"] == 1


def test_refresh_endpoint_returns_400_on_config_error(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    # No config.json written — load_config should raise ConfigError.

    response = client.post("/radar/refresh")

    assert response.status_code == 400


def test_add_item_returns_502_on_fetch_error(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    from app.ingestion.fetcher import FetchError

    def _raise_fetch_error(url, site_cookies=None):
        raise FetchError("boom")

    monkeypatch.setattr("app.routers.radar.fetch_url", _raise_fetch_error)

    response = client.post("/radar/items/i1/add")

    assert response.status_code == 502
    assert "detail" in response.json()

    # Item must remain 'new' and safely retryable, not corrupted.
    ids = [i["id"] for i in client.get("/radar").json()["items"]]
    assert ids == ["i1"]


def test_add_item_returns_409_if_already_claimed(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    from app.radar_store.store import claim_radar_item

    # Simulate a first in-flight request already having claimed the item.
    assert claim_radar_item(db_path, "i1") is True

    response = client.post("/radar/items/i1/add")

    assert response.status_code == 409


def test_add_item_rolls_back_to_new_on_fetch_failure(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    from app.ingestion.fetcher import FetchError

    def _raise_fetch_error(url, site_cookies=None):
        raise FetchError("boom")

    monkeypatch.setattr("app.routers.radar.fetch_url", _raise_fetch_error)

    response = client.post("/radar/items/i1/add")

    assert response.status_code == 502

    from app.radar_store.store import get_radar_item

    # Must roll back to 'new', not get stuck in 'adding' forever.
    assert get_radar_item(db_path, "i1")["status"] == "new"


def test_add_item_rolls_back_to_new_on_unmapped_exception(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    def _raise_unmapped_error(url, site_cookies=None):
        raise ValueError("unexpected parsing failure")

    monkeypatch.setattr("app.routers.radar.fetch_url", _raise_unmapped_error)

    try:
        client.post("/radar/items/i1/add")
    except ValueError:
        pass  # TestClient re-raises unhandled exceptions by default; that's fine here.

    from app.radar_store.store import get_radar_item

    # Even an exception type outside the mapped (FetchError, ConfigError,
    # ProviderError, OSError) tuple must not leave the item stuck in 'adding'.
    assert get_radar_item(db_path, "i1")["status"] == "new"


def test_release_radar_item_does_not_resurrect_concurrent_dismiss(tmp_path: Path):
    # Regression test for a race where add's rollback-to-'new' on failure
    # could clobber a dismiss that landed concurrently while the item was
    # claimed (status='adding'). release_radar_item's conditional UPDATE
    # (WHERE status = 'adding') must be a no-op once the item has moved on
    # to 'dismissed'.
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    from app.radar_store.store import claim_radar_item, get_radar_item, release_radar_item, update_radar_item_status

    # Simulate an in-flight add having claimed the item.
    assert claim_radar_item(db_path, "i1") is True
    # Simulate a concurrent dismiss request landing while the add is in flight.
    update_radar_item_status(db_path, "i1", status="dismissed")
    # The add now fails and tries to roll back its claim.
    release_radar_item(db_path, "i1")

    # Must still be 'dismissed', not resurrected to 'new'.
    assert get_radar_item(db_path, "i1")["status"] == "dismissed"


def test_add_item_falls_back_to_excerpt_when_site_blocks_fetch(tmp_path: Path, monkeypatch, background_analysis_calls):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A",
        summary="via Some Newsletter: why agents may not need an LLM for control flow",
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    from app.ingestion.fetcher import FetchBlockedError

    def _blocked(url, site_cookies=None):
        raise FetchBlockedError("This site blocks automated requests.")

    monkeypatch.setattr("app.routers.radar.fetch_url", _blocked)

    response = client.post("/radar/items/i1/add")

    assert response.status_code == 200
    source = client.get(f"/sources/{response.json()['id']}").json()
    assert source["title"] == "A"
    assert "why agents may not need an LLM" in source["content"]
    assert "full article couldn't be fetched" in source["content"]
    assert background_analysis_calls == [response.json()["id"]]

    from app.radar_store.store import get_radar_item
    from app.repositories.source_repository import list_source_urls

    assert get_radar_item(db_path, "i1")["status"] == "added"
    assert "https://example.com/a" in list_source_urls(tmp_path)


def _insert_item(db_path, summary):
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary=summary,
        published_at=None, relevance_score=0.8, quality_score=0.5, reasoning="r",
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def test_add_item_keeps_transient_fetch_failure_retryable_even_with_excerpt(tmp_path: Path, monkeypatch):
    # A timeout or 5xx may succeed in a minute, so it must not be saved as a
    # teaser for good: 502 and back to 'new', as before the excerpt fallback.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    _insert_item(db_path, "a perfectly good blurb")

    from app.ingestion.fetcher import FetchTimeoutError

    def _timeout(url, site_cookies=None):
        raise FetchTimeoutError("timed out")

    monkeypatch.setattr("app.routers.radar.fetch_url", _timeout)

    assert client.post("/radar/items/i1/add").status_code == 502

    from app.radar_store.store import get_radar_item

    assert get_radar_item(db_path, "i1")["status"] == "new"
    assert not (tmp_path / "library").exists() or not any((tmp_path / "library").iterdir())


def test_add_item_excerpt_fallback_saves_html_summary_as_text(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    _insert_item(db_path, "<p>Some <b>HTML</b> summary</p>")

    from app.ingestion.fetcher import FetchBlockedError

    def _blocked(url, site_cookies=None):
        raise FetchBlockedError("This site blocks automated requests.")

    monkeypatch.setattr("app.routers.radar.fetch_url", _blocked)

    source_id = client.post("/radar/items/i1/add").json()["id"]

    content = client.get(f"/sources/{source_id}").json()["content"]
    assert content.startswith("Some HTML summary")
    assert "<" not in content


def test_excerpt_only_source_does_not_block_capturing_the_full_page(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _write_config(tmp_path)
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    _insert_item(db_path, "a blurb")

    from app.ingestion.fetcher import FetchBlockedError

    def _blocked(url, site_cookies=None):
        raise FetchBlockedError("This site blocks automated requests.")

    monkeypatch.setattr("app.routers.radar.fetch_url", _blocked)
    excerpt_id = client.post("/radar/items/i1/add").json()["id"]

    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "full body")
    response = client.post(
        "/sources", json={"url": "https://example.com/a", "html": "<html><title>A</title>full body</html>"}
    )

    body = response.json()
    assert body["id"] != excerpt_id
    assert not body.get("duplicate")
    assert body["content"] == "full body"


def _insert(db_path: Path, item_id: str, days_ago: float) -> None:
    insert_radar_item(
        db_path, item_id=item_id, source_id="seed_0", url=f"https://example.com/{item_id}", title=item_id,
        summary="s", published_at=None, relevance_score=0.5, quality_score=0.5, reasoning="r",
        created_at=(datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(),
    )


def test_dismiss_many_clears_only_the_given_unadded_items(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    _insert(db_path, "six_days", 6)
    _insert(db_path, "four_days", 4)
    _insert(db_path, "added_old", 7)
    from app.radar_store.store import get_radar_item, update_radar_item_status

    update_radar_item_status(db_path, "added_old", status="added", added_source_id="src_1")

    response = client.post("/radar/items/dismiss-many", json={"ids": ["six_days", "added_old", "missing"]})

    assert response.status_code == 200
    assert response.json()["ids"] == ["six_days"]
    assert [i["id"] for i in client.get("/radar").json()["items"]] == ["four_days"]
    assert get_radar_item(db_path, "added_old")["status"] == "added"


def test_dismiss_many_never_touches_ids_it_was_not_given(tmp_path: Path, monkeypatch):
    # An expired 'new' item (hidden from GET /radar) must not be swept up.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    _insert(db_path, "visible6", 6)
    _insert(db_path, "expired20", 20)
    from app.radar_store.store import get_radar_item

    ids = client.post("/radar/items/dismiss-many", json={"ids": ["visible6"]}).json()["ids"]

    assert ids == ["visible6"]
    assert get_radar_item(db_path, "expired20")["status"] == "new"


def test_restore_brings_cleared_items_back(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    _insert(db_path, "old", 6)
    ids = client.post("/radar/items/dismiss-many", json={"ids": ["old"]}).json()["ids"]
    assert client.get("/radar").json()["items"] == []

    response = client.post("/radar/items/restore", json={"ids": ids})

    assert response.status_code == 204
    assert [i["id"] for i in client.get("/radar").json()["items"]] == ["old"]
