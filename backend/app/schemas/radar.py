"""Pydantic models for Radar: feed sources, boost topics, and ranked
recommendation items. See
docs/superpowers/specs/2026-08-02-radar-content-discovery-design.md.
"""

from pydantic import BaseModel, Field


class FeedSource(BaseModel):
    id: str
    name: str
    url: str
    enabled: bool
    last_fetched_at: str | None = None
    last_fetch_status: str | None = None
    last_fetch_error: str | None = None
    created_at: str


class FeedSourceCreateRequest(BaseModel):
    name: str
    url: str


class FeedSourceUpdateRequest(BaseModel):
    name: str | None = None
    url: str | None = None
    enabled: bool | None = None


class FeedSourceList(BaseModel):
    sources: list[FeedSource] = []


class BoostTopic(BaseModel):
    id: str
    term: str
    created_at: str


class BoostTopicCreateRequest(BaseModel):
    term: str


class BoostTopicList(BaseModel):
    topics: list[BoostTopic] = []


class RadarItem(BaseModel):
    id: str
    source_id: str
    url: str
    title: str
    summary: str
    published_at: str | None = None
    relevance_score: float
    quality_score: float
    reasoning: str
    status: str
    added_source_id: str | None = None
    created_at: str


class RadarItemList(BaseModel):
    items: list[RadarItem] = []


class RadarDismissStaleRequest(BaseModel):
    """POST /radar/items/dismiss-stale: clear 'new' items that have sat on
    Radar for at least this many days without being added."""

    older_than_days: int = Field(default=5, ge=1)


class RadarItemIds(BaseModel):
    ids: list[str] = []


class RadarRefreshSummary(BaseModel):
    per_source: dict[str, dict] = {}


class RadarRefreshJobStatus(BaseModel):
    """Live snapshot of a background refresh (GET /radar/refresh/status)."""

    id: str
    status: str  # running | done | error
    phase: str  # fetching | filtering | judging | saving
    done: int
    total: int
    current_label: str | None = None
    errors: list[str] = []
    phase_totals: dict[str, int] = {}  # phase -> its total (feeds, candidates, shortlist, ...)
    progress: float  # 0–1, weighted across phases
    started_at: str
    finished_at: str | None = None
    elapsed_seconds: float
    eta_seconds: float | None = None
    summary: dict[str, dict] | None = None
    new_count: int | None = None
    error: str | None = None
