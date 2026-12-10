from pathlib import Path

from app.radar_store.store import (
    get_radar_item,
    init_db,
    insert_boost_topic,
    insert_radar_item,
    list_all_radar_item_urls,
    list_boost_topics,
    list_new_radar_items,
    radar_db_path,
    update_radar_item_status,
)


def test_boost_topic_crud(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)

    insert_boost_topic(db_path, "b1", "loop engineering", "2026-08-02T00:00:00+00:00")
    topics = list_boost_topics(db_path)
    assert len(topics) == 1
    assert topics[0]["term"] == "loop engineering"


def test_insert_radar_item_dedupes_by_url(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)

    kwargs = dict(
        item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="summary",
        published_at=None, relevance_score=0.8, quality_score=0.6, reasoning="matches interests",
        created_at="2026-08-02T00:00:00+00:00",
    )
    assert insert_radar_item(db_path, **kwargs) is True
    # Same URL again (e.g. a later run re-fetches the same item) — must not duplicate.
    kwargs["item_id"] = "i2"
    assert insert_radar_item(db_path, **kwargs) is False

    assert list_all_radar_item_urls(db_path) == {"https://example.com/a"}


def test_list_new_radar_items_orders_by_relevance_and_respects_cutoff(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)

    insert_radar_item(
        db_path, item_id="old", source_id="seed_0", url="https://example.com/old", title="Old", summary="s",
        published_at=None, relevance_score=0.9, quality_score=0.5, reasoning="r",
        created_at="2026-01-01T00:00:00+00:00",
    )
    insert_radar_item(
        db_path, item_id="low", source_id="seed_0", url="https://example.com/low", title="Low", summary="s",
        published_at=None, relevance_score=0.3, quality_score=0.5, reasoning="r",
        created_at="2026-08-02T00:00:00+00:00",
    )
    insert_radar_item(
        db_path, item_id="high", source_id="seed_0", url="https://example.com/high", title="High", summary="s",
        published_at=None, relevance_score=0.95, quality_score=0.5, reasoning="r",
        created_at="2026-08-02T00:00:00+00:00",
    )

    items = list_new_radar_items(db_path, cutoff_iso="2026-07-01T00:00:00+00:00")
    assert [i["id"] for i in items] == ["high", "low"]  # "old" excluded by cutoff, rest ranked by relevance desc


def test_update_radar_item_status(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.6, reasoning="r",
        created_at="2026-08-02T00:00:00+00:00",
    )

    update_radar_item_status(db_path, "i1", status="added", added_source_id="src123")

    item = get_radar_item(db_path, "i1")
    assert item["status"] == "added"
    assert item["added_source_id"] == "src123"


def test_claim_radar_item_is_atomic(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.6, reasoning="r",
        created_at="2026-08-02T00:00:00+00:00",
    )

    from app.radar_store.store import claim_radar_item

    assert claim_radar_item(db_path, "i1") is True
    assert get_radar_item(db_path, "i1")["status"] == "adding"
    # Second claim on the same item must fail — it's no longer 'new'.
    assert claim_radar_item(db_path, "i1") is False


def test_claim_radar_item_fails_on_missing_item(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)

    from app.radar_store.store import claim_radar_item

    assert claim_radar_item(db_path, "nonexistent") is False


def test_release_radar_item_resets_adding_to_new(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i1", source_id="seed_0", url="https://example.com/a", title="A", summary="s",
        published_at=None, relevance_score=0.8, quality_score=0.6, reasoning="r",
        created_at="2026-08-02T00:00:00+00:00",
    )

    from app.radar_store.store import claim_radar_item, release_radar_item

    assert claim_radar_item(db_path, "i1") is True
    assert get_radar_item(db_path, "i1")["status"] == "adding"

    release_radar_item(db_path, "i1")

    assert get_radar_item(db_path, "i1")["status"] == "new"


def test_init_db_adds_canonical_url_to_an_existing_radar_db(tmp_path: Path):
    import sqlite3

    db_path = radar_db_path(tmp_path)
    db_path.parent.mkdir(parents=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE radar_items (id TEXT PRIMARY KEY, source_id TEXT NOT NULL, url TEXT NOT NULL UNIQUE, "
            "title TEXT NOT NULL, summary TEXT NOT NULL, published_at TEXT NULL, relevance_score REAL NOT NULL, "
            "quality_score REAL NOT NULL, reasoning TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new', "
            "added_source_id TEXT NULL, created_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO radar_items VALUES ('old', 's1', 'https://example.com/old', 'T', '', NULL, 0.5, 0.5, 'r', 'new', NULL, '2026-01-01')"
        )

    init_db(db_path)
    insert_radar_item(
        db_path, item_id="i2", source_id="s1", url="https://example.com/p/2?source=email", title="T2", summary="",
        published_at=None, relevance_score=0.5, quality_score=0.5, reasoning="r", created_at="2026-01-02",
        canonical_url="https://example.com/two",
    )

    assert list_all_radar_item_urls(db_path) == {
        "https://example.com/old", "https://example.com/p/2?source=email", "https://example.com/two",
    }
