"""Runs a source's analysis (system graph + concept-graph population) and
writes analysis.json. Shared by POST /sources/{id}/analyze and the
analyze-on-ingest background task, so both go through one single-flight
guard per source: a second caller that arrives while a run is in flight
waits for it and reuses its result instead of paying for a duplicate run.
"""

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from langfuse import get_client, observe
from langgraph.checkpoint.sqlite import SqliteSaver

from app.concept_graph.pipeline import process_source_concepts
from app.graph import build_system_graph, checkpoint_db_path
from app.providers.factory import build_provider
from app.repositories.config_repository import (
    load_brave_api_key,
    load_config,
    load_embeddings_api_key,
    load_embeddings_model,
)
from app.repositories.source_repository import SourceRecord, get_source, read_analysis, write_analysis
from app.schemas.analysis import AnalysisResult

logger = logging.getLogger(__name__)

# One Lock per source, never removed: same personal-library-scale reasoning
# as _dedup_locks in app/routers/sources.py.
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(data_root: Path, source_id: str) -> threading.Lock:
    key = f"{data_root}:{source_id}"
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def load_llm_and_embeddings(data_root: Path):
    """Returns (provider, embeddings_api_key, brave_api_key, embeddings_model)
    or raises ConfigError."""
    config = load_config(data_root)
    embeddings_api_key = load_embeddings_api_key(data_root)
    brave_api_key = load_brave_api_key(data_root)
    embeddings_model = load_embeddings_model(data_root)
    return build_provider(config, data_root), embeddings_api_key, brave_api_key, embeddings_model


@observe(name="analyze-source", capture_input=False)
def analyze_source(data_root: Path, record: SourceRecord) -> AnalysisResult:
    """Analyze `record` and persist the result. Raises ConfigError,
    ProviderMissingError or ProviderConfigError for setup problems no retry
    can fix (the caller maps them); everything else lands in the result's
    per-field *_error values.

    A caller that finds a run already in flight gets that run's result, even
    if it meant to retry errored fields: retrying again is one more click,
    while a second concurrent run would pay twice for the same fields."""
    get_client().update_current_span(input={"source_id": record.id})
    lock = _lock_for(data_root, record.id)
    if not lock.acquire(blocking=False):
        # Another run for this source is in flight (typically the
        # analyze-on-ingest task when the user opens the article right away).
        # Wait for it, then hand back what it wrote; run again only if it
        # wrote nothing (it failed before analysis.json).
        with lock:
            finished = read_analysis(data_root, record.id)
            return finished if finished is not None else _run(data_root, record)
    try:
        return _run(data_root, record)
    finally:
        lock.release()


def _run(data_root: Path, record: SourceRecord) -> AnalysisResult:
    config = load_config(data_root)

    # Seed the graph with any previously-saved partial result so a retry only
    # recomputes fields that are still missing/errored (see app/graph.py's
    # _analyze_node, which copies these into the analysis subgraph's input).
    existing = read_analysis(data_root, record.id)

    # The checkpointer opens a sqlite connection for this run only.
    with SqliteSaver.from_conn_string(str(checkpoint_db_path(data_root))) as checkpointer:
        graph = build_system_graph(checkpointer)
        state = {
            "source_id": record.id,
            "title": record.title,
            "content": record.content,
            "data_root": data_root,
            "config": config,
            "result": existing,
        }
        # thread_id=source_id ties this run's checkpoints to the source.
        # ProviderMissingError/ProviderConfigError propagate on purpose: they
        # are config-level problems no in-graph retry can fix, and letting
        # them through keeps the graph from writing an all-null "Ready"
        # analysis.json (see _complete_with_retry in app/analysis/nodes.py).
        output = graph.invoke(state, config={"configurable": {"thread_id": record.id}})

    result = output["result"]

    # Auto-populate the concept graph from the digest's concepts. A failure
    # here surfaces via concept_graph_error rather than blocking the
    # already-computed digest/critique/claims. The broad except is
    # intentional: anything escaping here would skip write_analysis below and
    # strand the source looking like "still Processing" (status is inferred
    # from file existence, not stored).
    if result.digest and result.digest.concepts:
        try:
            llm_provider, embeddings_api_key, brave_api_key, embeddings_model = load_llm_and_embeddings(data_root)
            _, _, _, concept_graph_error = process_source_concepts(
                data_root, record.id, result.digest.concepts, llm_provider, embeddings_api_key,
                brave_api_key=brave_api_key, embeddings_model=embeddings_model,
            )
            result.concept_graph_error = concept_graph_error
        except Exception as exc:
            result.concept_graph_error = str(exc)

    write_analysis(data_root, record.id, result)
    return result


# Background analyses run one at a time. Adding a batch of Radar items would
# otherwise start every analysis at once: N x 4 provider calls (CLI
# subprocesses or an API burst that hits rate limits and gets persisted as
# *_error fields), and concurrent runs racing in the concept graph's
# check-then-insert dedup (_dedupe_and_insert), duplicating shared concepts.
_background = ThreadPoolExecutor(max_workers=1, thread_name_prefix="analyze-on-ingest")


def analyze_in_background(data_root: Path, source_id: str) -> Future:
    """Analyze-on-ingest: queue the analysis of a just-added source, so it is
    ready (or under way) by the time the user opens it."""
    return _background.submit(_analyze_queued, data_root, source_id)


def _analyze_queued(data_root: Path, source_id: str) -> None:
    """Never raises: on any failure it only logs and leaves no analysis.json,
    so opening the source retries through the normal POST /analyze path,
    which shows the error to the user."""
    # Checked when the job's turn comes, not when it was queued: the user
    # may have opened the source (and analyzed it via POST /analyze) while
    # it waited.
    record = get_source(data_root, source_id)
    if record is None or read_analysis(data_root, source_id) is not None:
        return
    try:
        analyze_source(data_root, record)
    except Exception:
        logger.exception("Background analysis failed source_id=%s", source_id)
