"""API routes for Radar: curated RSS source CRUD, manual interest boost
topics, and the refresh/list/add/dismiss recommendation flow. See
docs/superpowers/specs/2026-08-02-radar-content-discovery-design.md.
"""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import JSONResponse

from app.analysis.runner import analyze_in_background
from app.core.config import get_data_root
from app.ingestion.extractor import extract_content
from app.ingestion.tidy import tidy_content
from app.ingestion.fetcher import FetchError, FetchRefusedError, fetch_url
from app.ingestion.title import extract_title
from app.providers.base import ProviderError
from app.providers.factory import build_provider
from app.radar.fetcher import plain_text
from app.radar.pipeline import refresh_radar
from app.radar.refresh_job import RadarRefreshJob
from app.radar_store.store import (
    claim_radar_item,
    delete_boost_topic,
    delete_feed_source,
    dismiss_stale_radar_items,
    get_boost_topic,
    get_feed_source,
    get_radar_item,
    init_db,
    insert_boost_topic,
    insert_feed_source,
    list_boost_topics,
    list_feed_sources,
    list_new_radar_items,
    radar_db_path,
    release_radar_item,
    restore_radar_items,
    update_feed_source,
    update_radar_item_status,
)
from app.repositories.config_repository import ConfigError, load_config, load_embeddings_api_key, load_embeddings_model
from app.repositories.source_repository import SourceRecord, create_source, create_source_from_url
from app.schemas.radar import (
    BoostTopic,
    BoostTopicCreateRequest,
    BoostTopicList,
    FeedSource,
    FeedSourceCreateRequest,
    FeedSourceList,
    FeedSourceUpdateRequest,
    RadarDismissStaleRequest,
    RadarItemIds,
    RadarItem,
    RadarItemList,
    RadarRefreshJobStatus,
    RadarRefreshSummary,
)

router = APIRouter(prefix="/radar", tags=["radar"])

# Radar items are ephemeral recommendations, not a permanent archive — items
# still 'new' after this many days drop out of GET /radar (though they stay
# in radar.db for dedup purposes via list_all_radar_item_urls).
RADAR_ITEM_EXPIRY_DAYS = 14


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_db():
    # init_db is idempotent (CREATE TABLE IF NOT EXISTS + seed-only-if-empty),
    # so calling it on every request is cheap and keeps each endpoint
    # self-contained without a startup hook.
    db_path = radar_db_path(get_data_root())
    init_db(db_path)
    return db_path


@router.get("/sources", response_model=FeedSourceList)
def get_sources_endpoint() -> FeedSourceList:
    db_path = _ensure_db()
    return FeedSourceList(sources=list_feed_sources(db_path))


@router.post("/sources", response_model=FeedSource)
def post_source_endpoint(payload: FeedSourceCreateRequest) -> FeedSource:
    db_path = _ensure_db()
    source_id = f"fs_{uuid.uuid4().hex[:10]}"
    insert_feed_source(db_path, source_id, payload.name, payload.url, _now_iso())
    return FeedSource(**get_feed_source(db_path, source_id))


@router.patch("/sources/{source_id}", response_model=FeedSource)
def patch_source_endpoint(source_id: str, payload: FeedSourceUpdateRequest) -> FeedSource:
    db_path = _ensure_db()
    if get_feed_source(db_path, source_id) is None:
        raise HTTPException(status_code=404, detail="Feed source not found")
    update_feed_source(db_path, source_id, name=payload.name, url=payload.url, enabled=payload.enabled)
    return FeedSource(**get_feed_source(db_path, source_id))


@router.delete("/sources/{source_id}", status_code=204)
def delete_source_endpoint(source_id: str):
    db_path = _ensure_db()
    if get_feed_source(db_path, source_id) is None:
        raise HTTPException(status_code=404, detail="Feed source not found")
    delete_feed_source(db_path, source_id)
    return Response(status_code=204)


@router.get("/boost-topics", response_model=BoostTopicList)
def get_boost_topics_endpoint() -> BoostTopicList:
    db_path = _ensure_db()
    return BoostTopicList(topics=list_boost_topics(db_path))


@router.post("/boost-topics", response_model=BoostTopic)
def post_boost_topic_endpoint(payload: BoostTopicCreateRequest) -> BoostTopic:
    db_path = _ensure_db()
    topic_id = f"bt_{uuid.uuid4().hex[:10]}"
    created_at = _now_iso()
    insert_boost_topic(db_path, topic_id, payload.term, created_at)
    return BoostTopic(id=topic_id, term=payload.term, created_at=created_at)


@router.delete("/boost-topics/{topic_id}", status_code=204)
def delete_boost_topic_endpoint(topic_id: str):
    db_path = _ensure_db()
    if get_boost_topic(db_path, topic_id) is None:
        raise HTTPException(status_code=404, detail="Boost topic not found")
    delete_boost_topic(db_path, topic_id)
    return Response(status_code=204)


# One shared job for the process: the Radar page polls its status while a
# run is going (see app/radar/refresh_job.py).
_refresh_job: RadarRefreshJob | None = None


def _get_refresh_job() -> RadarRefreshJob:
    global _refresh_job
    if _refresh_job is None:
        _refresh_job = RadarRefreshJob(_ensure_db())
    return _refresh_job


@router.post("/refresh")
def post_refresh_endpoint(wait: bool = False):
    """Start a Radar refresh in the background and return its job (202).

    `?wait=true` keeps the original blocking behaviour and response shape
    (RadarRefreshSummary) for scripts and tests. If a run is already going,
    that run's job is returned instead of starting another.
    """
    data_root = get_data_root()
    try:
        config = load_config(data_root)
        embeddings_api_key = load_embeddings_api_key(data_root)
        embeddings_model = load_embeddings_model(data_root)
    except ConfigError as exc:
        # Same failure mode as the CLI twin (scripts/radar_refresh.py), which
        # catches this and reports it as a JSON error rather than crashing —
        # both entry points to the same operation should degrade the same way.
        raise HTTPException(status_code=400, detail=str(exc))
    provider = build_provider(config, data_root)

    if wait:
        summary = refresh_radar(data_root, provider, embeddings_api_key, embeddings_model=embeddings_model)
        return RadarRefreshSummary(per_source=summary)

    def run(on_progress):
        return refresh_radar(
            data_root, provider, embeddings_api_key,
            embeddings_model=embeddings_model, on_progress=on_progress,
        )

    snapshot = _get_refresh_job().start(run)
    return JSONResponse(status_code=202, content=RadarRefreshJobStatus(**snapshot).model_dump())


@router.get("/refresh/status", response_model=RadarRefreshJobStatus | None)
def get_refresh_status_endpoint():
    """The current run's progress, or the last finished run, or null."""
    snapshot = _get_refresh_job().snapshot()
    return RadarRefreshJobStatus(**snapshot) if snapshot else None


@router.get("", response_model=RadarItemList)
def get_radar_items_endpoint() -> RadarItemList:
    db_path = _ensure_db()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RADAR_ITEM_EXPIRY_DAYS)).isoformat()
    return RadarItemList(items=[RadarItem(**i) for i in list_new_radar_items(db_path, cutoff)])


EXCERPT_ONLY_NOTE = "Saved from the feed's excerpt: the full article couldn't be fetched"


def _add_to_library(data_root: Path, item: dict) -> SourceRecord:
    """Save a Radar item as a library source: the full page when it can be
    fetched, otherwise, when the site refuses outright (bot wall, login wall,
    other 4xx), the excerpt the feed or newsletter gave for it, which was
    good enough to judge it by (see _article_text in app/radar/pipeline.py).
    Transient failures (5xx, timeouts, network errors) still raise so the
    item stays retryable instead of being kept as a teaser for good."""
    try:
        html = fetch_url(item["url"])
    except FetchRefusedError as exc:
        # Older rows may still hold a feed's HTML summary.
        excerpt = plain_text(item["summary"])
        if not excerpt:
            raise
        content = f"{excerpt}\n\n_{EXCERPT_ONLY_NOTE} ({exc.message.rstrip('.')}). Original: {item['url']}_"
        return create_source(data_root, item["title"], content, source_url=item["url"])
    title = extract_title(html, item["url"]) or item["title"]
    content = tidy_content(extract_content(html, item["url"], data_root), title, data_root)
    return create_source_from_url(data_root, item["url"], title, html, content)


@router.post("/items/{item_id}/add")
def post_add_item_endpoint(item_id: str):
    db_path = _ensure_db()
    item = get_radar_item(db_path, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Radar item not found")

    if not claim_radar_item(db_path, item_id):
        raise HTTPException(
            status_code=409,
            detail="Radar item is already being added, has been added, or is no longer available",
        )

    try:
        data_root = get_data_root()
        record = _add_to_library(data_root, item)
    except (FetchError, ConfigError, ProviderError, OSError) as exc:
        # Claim succeeded but the add itself failed — roll back to 'new' so
        # the item is still visible in GET /radar and safely retryable,
        # instead of being stuck in 'adding' forever. Use release_radar_item
        # (conditional on status still being 'adding') rather than an
        # unconditional update, so a concurrent dismiss that landed while
        # this add was in flight isn't resurrected back to 'new'.
        release_radar_item(db_path, item_id)
        raise HTTPException(status_code=502, detail=f"Failed to add item: {exc}")
    except Exception:
        # Any other failure (unexpected parsing/provider error not covered by the
        # 502 mapping above) must still roll the claim back to 'new' — otherwise
        # the item is permanently stuck in 'adding': un-retryable and invisible
        # to GET /radar, which only lists status='new'. Same conditional
        # rollback as above.
        release_radar_item(db_path, item_id)
        raise

    update_radar_item_status(db_path, item_id, status="added", added_source_id=record.id)
    # Analyze on ingest (queued, one at a time), so the article is ready
    # to read (with analysis done or under way) when the user opens it.
    # Excerpt-only saves are analyzed too: same as opening one always did,
    # and a short excerpt costs few tokens.
    analyze_in_background(data_root, record.id)
    return {"id": record.id, "title": record.title}


@router.post("/items/{item_id}/dismiss", status_code=204)
def post_dismiss_item_endpoint(item_id: str):
    db_path = _ensure_db()
    item = get_radar_item(db_path, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Radar item not found")
    if item["status"] == "added":
        # update_radar_item_status does an unconditional SET added_source_id
        # = ? (default None) — dismissing an already-added item would wipe
        # out the link to the library source it was added as.
        raise HTTPException(status_code=409, detail="Cannot dismiss an item that has already been added to the library")
    update_radar_item_status(db_path, item_id, status="dismissed")
    return Response(status_code=204)


@router.post("/items/dismiss-stale", response_model=RadarItemIds)
def post_dismiss_stale_endpoint(payload: RadarDismissStaleRequest) -> RadarItemIds:
    """One-click cleanup: dismiss items that have sat on Radar for
    `older_than_days` or more without being added. Returns the dismissed ids
    so the UI can offer Undo via POST /radar/items/restore."""
    db_path = _ensure_db()
    before = (datetime.now(timezone.utc) - timedelta(days=payload.older_than_days)).isoformat()
    return RadarItemIds(ids=dismiss_stale_radar_items(db_path, before))


@router.post("/items/restore", status_code=204)
def post_restore_items_endpoint(payload: RadarItemIds):
    """Undo for dismissals: dismissed items go back to 'new'."""
    db_path = _ensure_db()
    restore_radar_items(db_path, payload.ids)
    return Response(status_code=204)
