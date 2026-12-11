"""Orchestrates one Radar refresh run: fetch each enabled source's RSS feed,
dedup against the library and prior runs, coarse-filter by embedding
similarity, fetch full content + LLM-judge the shortlist, and persist
survivors. A per-source or per-item failure is recorded/skipped rather than
aborting the whole run. See
docs/superpowers/specs/2026-08-02-radar-content-discovery-design.md.
"""

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from app.graph_store.store import graph_db_path
from app.graph_store.store import init_db as init_graph_db
from app.ingestion.canonical import canonical_url
from app.ingestion.extractor import extract_content
from app.ingestion.fetcher import fetch_page
from app.providers.base import Provider, ProviderConfigError, ProviderMissingError
from app.radar.fetcher import fetch_feed_items
from app.radar.judge import judge_item
from app.radar.newsletters import fetch_newsletter_items, is_gmail_source
from app.radar.ranking import coarse_filter, filter_new_items
from app.radar_store.store import (
    init_db,
    insert_radar_item,
    list_all_radar_item_urls,
    list_boost_topics,
    list_feed_sources,
    radar_db_path,
    update_feed_source_fetch_status,
)
from app.repositories.config_repository import DEFAULT_EMBEDDINGS_MODEL, load_site_cookies
from app.repositories.source_repository import list_source_urls

logger = logging.getLogger(__name__)

# Coarse-filtered candidates that still judge as low-relevance (e.g. on a
# fresh install with an empty concept graph and no boost topics, where every
# coarse score is 0.0) are noise, not a recommendation — persisted with
# status='rejected' so they're excluded from GET /radar but retained for
# cross-run dedup, regardless of how they ranked in the shortlist.
RADAR_RELEVANCE_FLOOR = 0.15


EXCERPT_NOTE = "(Judged from the source's excerpt; the full article couldn't be read, likely a paywall.)"


def _article_text(item: dict, data_root: Path) -> tuple[str, bool, str]:
    """(text to judge, whether it is only the excerpt, the article's
    canonical URL — the item's own URL when the page couldn't be read). Full article text
    when the page can be fetched; otherwise the excerpt the source itself
    gave (an RSS summary, or a newsletter's blurb about the story). A page
    that extracts to less text than that excerpt is a paywall teaser or a
    login wall, so the excerpt is the better read. Items with no excerpt
    keep the old behavior: a fetch failure propagates and the item is
    persisted as rejected."""
    excerpt = item.get("summary", "").strip()
    try:
        html, final_url = fetch_page(item["url"], load_site_cookies(data_root))
        text = extract_content(html, item["url"], data_root)
    except (ProviderMissingError, ProviderConfigError):
        raise
    except Exception:  # noqa: BLE001 - any fetch/extract failure falls back to the excerpt when there is one
        if not excerpt:
            raise
        return f"{item['title']}\n\n{excerpt}", True, item["url"]
    if excerpt and len(text) < len(excerpt):
        # The page we landed on is a paywall/consent wall, not the article:
        # its canonical URL names the wall, which many articles share.
        return f"{item['title']}\n\n{excerpt}", True, item["url"]
    return text, False, canonical_url(html, final_url)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Progress callback: called with one event dict at every phase change and
# after each feed / judged item. Keys: phase ("fetching" | "filtering" |
# "judging" | "saving"), done, total, current_label, errors (list of
# "<source>: <message>" strings so far). Purely observational — the run
# behaves identically with or without it.
ProgressCallback = Callable[[dict], None]


def refresh_radar(
    data_root: Path, provider: Provider, embeddings_api_key: str, embeddings_model: str = DEFAULT_EMBEDDINGS_MODEL,
    on_progress: ProgressCallback | None = None, source_ids: set[str] | None = None,
) -> dict:
    """Run one Radar refresh pass across all enabled feed sources.

    Returns {source_name: {"fetched": int, "new": int, "error": str | None}}.
    "new" means "how many of this source's items ended up in the final
    persisted set" — since coarse-filtering happens once per RUN (not once
    per source, see below), a source can legitimately end up with new == 0
    even on a clean fetch if none of its items made the global top-N cut.

    Runs in two passes:
      1. Fetch + dedup each source's feed. A source's own fetch health
         (ok/error) is recorded here, independent of what happens to its
         items afterwards. A per-source failure (bad feed XML, a malformed
         entry, a network error) is recorded on that source and does not
         abort the run for other sources.
      2. Coarse-filter the COMBINED candidate pool from every source ONCE,
         then fetch full content + LLM-judge just that one shortlist (at
         most top_n items total per run, not top_n per source). Items below
         the coarse-filter's top-N cutoff, and items whose judged relevance
         falls below RADAR_RELEVANCE_FLOOR, are both persisted with
         status='rejected' (excluded from GET /radar, but kept for cross-run
         dedup so a losing candidate isn't re-embedded/re-judged on a future
         run) rather than dropped. A per-item content-fetch/judgment failure
         is logged and skipped; a systemic provider misconfiguration
         surfaced while judging is additionally recorded against that item's
         source for visibility, but still doesn't stop the rest of the
         shortlist from being judged.

    source_ids limits the run to those enabled sources (a catch-up run that
    retries only the ones that haven't succeeded today); None means all.
    """
    db_path = radar_db_path(data_root)
    init_db(db_path)
    g_db_path = graph_db_path(data_root)
    init_graph_db(g_db_path)

    # Dedup against both the existing library (already-captured sources) and
    # prior radar runs (already-surfaced-but-not-yet-added items).
    seen_urls = list_source_urls(data_root) | list_all_radar_item_urls(db_path)
    # Canonical URLs (see _article_text) that are already taken: everything
    # seen before this run, plus each article judged so far in it. Unlike
    # seen_urls, this run's raw item URLs stay out of it, so an article whose
    # canonical URL is its own link isn't mistaken for its own duplicate.
    known_canonicals = set(seen_urls)
    boost_terms = [t["term"] for t in list_boost_topics(db_path)]

    summary = {}
    combined_items = []  # new items from every enabled source, tagged with their source
    fetched_ok = {}  # source_id -> when its successful fetch started
    errors: list[str] = []

    def emit(phase: str, done: int, total: int, current_label: str | None = None) -> None:
        if on_progress is None:
            return
        try:
            on_progress({
                "phase": phase, "done": done, "total": total,
                "current_label": current_label, "errors": list(errors),
            })
        except Exception:  # noqa: BLE001 - a broken progress listener must never break the run
            logger.exception("Radar progress callback failed")

    enabled_sources = [
        s for s in list_feed_sources(db_path) if s["enabled"] and (source_ids is None or s["id"] in source_ids)
    ]
    emit("fetching", 0, len(enabled_sources))

    # Pass 1: fetch + dedup. A source's fetch status is settled here and
    # does not depend on later coarse-filter/judge outcomes.
    for index, source in enumerate(enabled_sources):
        emit("fetching", index, len(enabled_sources), source["name"])
        fetch_started = _now_iso()
        try:
            if is_gmail_source(source["url"]):
                raw_items = fetch_newsletter_items(source, data_root, provider)
            else:
                raw_items = fetch_feed_items(source["url"])
            new_items = filter_new_items(raw_items, seen_urls)
        except Exception as exc:  # noqa: BLE001 - any per-source fetch/dedup failure (bad feed XML, malformed entry, network error, ...) must not abort the run
            logger.warning("Radar fetch failed source=%s error=%s", source["name"], exc)
            update_feed_source_fetch_status(db_path, source["id"], status="error", error=str(exc))
            summary[source["name"]] = {"fetched": 0, "new": 0, "error": str(exc)}
            errors.append(f"{source['name']}: {exc}")
            continue

        # last_fetched_at is only advanced once these items reach ranking
        # (below): the Gmail source reads mail since last_fetched_at, so
        # advancing it on a run whose coarse filter then fails would drop
        # those newsletters for good.
        update_feed_source_fetch_status(db_path, source["id"], status="ok", error=None)
        fetched_ok[source["id"]] = fetch_started
        summary[source["name"]] = {"fetched": len(raw_items), "new": 0, "error": None}
        for item in new_items:
            combined_items.append({**item, "_source_id": source["id"], "_source_name": source["name"]})

    emit("fetching", len(enabled_sources), len(enabled_sources))
    emit("filtering", 0, len(combined_items))

    # Pass 2: coarse-filter the combined pool exactly once per run (not once
    # per source), so at most top_n items get the expensive full-content
    # fetch + LLM judgment regardless of how many sources are configured.
    # coarse_filter calls embed_text (ProviderConfigError on a bad/expired
    # embeddings key, or the broader ProviderError) and nearest_neighbors
    # (e.g. sqlite3.OperationalError if graph.db is locked by a concurrent
    # writer) — none of that is attributable to a single source anymore
    # since this is now a single run-level call, so any failure here just
    # means no items get judged this run; the pass-1 fetch-status bookkeeping
    # above is unaffected, but last_fetched_at stays put so the next run
    # retries these items.
    try:
        shortlist, below_cut = coarse_filter(
            g_db_path, embeddings_api_key, combined_items, boost_terms,
            embeddings_model=embeddings_model, return_rejected=True,
        )
    except Exception as exc:  # noqa: BLE001 - a run-level coarse-filter failure must not abort the run or discard pass-1 results
        logger.warning("Radar coarse filter failed error=%s", exc)
        shortlist, below_cut = [], []
    else:
        for source_id, started in fetched_ok.items():
            update_feed_source_fetch_status(db_path, source_id, status="ok", error=None, fetched_at=started)

    # Items that got embedded but didn't make the top-N cut are candidates
    # forever unless persisted here — without this, they'd be re-fetched,
    # re-embedded, and re-scored on every future run (they're never added to
    # list_all_radar_item_urls's dedup set otherwise), competing anew each
    # time against whatever else was fetched that run. Persisting them as
    # 'rejected' (same status the RADAR_RELEVANCE_FLOOR case below uses)
    # keeps them out of GET /radar while making them permanently dedup'd.
    for item in below_cut:
        insert_radar_item(
            db_path,
            item_id=uuid.uuid4().hex[:12],
            source_id=item["_source_id"],
            url=item["url"],
            title=item["title"],
            summary=item.get("summary", ""),
            published_at=item.get("published_at"),
            relevance_score=item["_coarse_score"],
            quality_score=0.0,
            reasoning="Not shortlisted for LLM review this run (coarse embedding similarity below the top-N cutoff).",
            created_at=_now_iso(),
            status="rejected",
        )

    emit("filtering", len(combined_items), len(combined_items))
    emit("judging", 0, len(shortlist))
    for index, item in enumerate(shortlist):
        source_name = item["_source_name"]
        emit("judging", index, len(shortlist), f"{source_name} — {item['title']}")
        try:
            article_text, from_excerpt, canonical = _article_text(item, data_root)
            if canonical in known_canonicals:
                # The same article under another link (a newsletter's short
                # link, a different tracking query, ...) is already in Radar
                # or the library: skip the LLM judgment and keep this link as
                # 'rejected' so later runs don't fetch it again.
                insert_radar_item(
                    db_path,
                    item_id=uuid.uuid4().hex[:12],
                    source_id=item["_source_id"],
                    url=item["url"],
                    title=item["title"],
                    summary=item.get("summary", ""),
                    published_at=item.get("published_at"),
                    relevance_score=item["_coarse_score"],
                    quality_score=0.0,
                    reasoning=f"Duplicate: the same article as {canonical}, already in Radar or the library.",
                    created_at=_now_iso(),
                    status="rejected",
                    canonical_url=canonical,
                )
                continue
            judgment = judge_item(provider, article_text, source_name, boost_terms)
            if from_excerpt:
                judgment["reasoning"] += f" {EXCERPT_NOTE}"
        except (ProviderMissingError, ProviderConfigError) as exc:
            # Systemic provider misconfiguration, not a per-item content
            # problem — record it against this item's source for
            # visibility, but keep judging the rest of the shortlist (which
            # may include items from other, healthy sources).
            logger.warning("Radar judgment failed url=%s error=%s", item["url"], exc)
            summary[source_name]["error"] = str(exc)
            if f"{source_name}: {exc}" not in errors:
                errors.append(f"{source_name}: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - any other per-item failure must not break the run
            logger.warning("Radar judgment failed url=%s error=%s", item["url"], exc)
            # Persist as 'rejected' rather than just skipping — a per-item
            # content-fetch/judgment failure (e.g. a host that blocks
            # automated requests, confirmed live against openai.com) would
            # otherwise never enter list_all_radar_item_urls's dedup set, so
            # the same permanently-failing URL gets re-fetched, re-embedded,
            # and re-blocked on every future run forever at real (if small)
            # embedding cost, for zero possible payoff. Same shape as the
            # RADAR_RELEVANCE_FLOOR persistence below.
            insert_radar_item(
                db_path,
                item_id=uuid.uuid4().hex[:12],
                source_id=item["_source_id"],
                url=item["url"],
                title=item["title"],
                summary=item.get("summary", ""),
                published_at=item.get("published_at"),
                relevance_score=item["_coarse_score"],
                quality_score=0.0,
                reasoning=f"Content fetch or judgment failed: {exc}",
                created_at=_now_iso(),
                status="rejected",
            )
            continue

        # Claimed only now that the article has a judgment stored under it
        # (below): a failed judgment must leave its other links free to try.
        known_canonicals.add(canonical)
        if judgment["relevance_score"] < RADAR_RELEVANCE_FLOOR:
            # Persist as 'rejected' rather than dropping it — list_new_radar_items
            # only returns status='new', so GET /radar is unaffected, but this
            # keeps the item in list_all_radar_item_urls's dedup set so it's never
            # re-fetched/re-embedded/re-judged by the LLM on a future refresh.
            insert_radar_item(
                db_path,
                item_id=uuid.uuid4().hex[:12],
                source_id=item["_source_id"],
                url=item["url"],
                title=item["title"],
                summary=item.get("summary", ""),
                published_at=item.get("published_at"),
                relevance_score=judgment["relevance_score"],
                quality_score=judgment["quality_score"],
                reasoning=judgment["reasoning"],
                created_at=_now_iso(),
                status="rejected",
                canonical_url=canonical,
            )
            continue

        inserted = insert_radar_item(
            db_path,
            item_id=uuid.uuid4().hex[:12],
            source_id=item["_source_id"],
            url=item["url"],
            title=item["title"],
            summary=item.get("summary", ""),
            published_at=item.get("published_at"),
            relevance_score=judgment["relevance_score"],
            quality_score=judgment["quality_score"],
            reasoning=judgment["reasoning"],
            created_at=_now_iso(),
            canonical_url=canonical,
        )
        if inserted:
            summary[source_name]["new"] += 1

    emit("judging", len(shortlist), len(shortlist))
    emit("saving", 0, 1)
    emit("saving", 1, 1)
    return summary
