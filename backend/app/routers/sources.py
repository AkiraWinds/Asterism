"""API routes for creating, listing, and analyzing sources."""

import hashlib
import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from app.analysis.nodes import run_triage
from app.analysis.runner import analyze_in_background, analyze_source, load_llm_and_embeddings
from app.analysis.state import AnalysisState
from app.chat.prompts import build_chat_prompt
from app.concept_graph.pipeline import process_highlight, promote_concept
from app.core.config import get_data_root
from app.graph_store.store import (
    delete_concept_highlights_for_highlight,
    delete_concept_highlights_for_source,
    delete_concept_sources_for_source,
    graph_db_path,
    init_db,
)
from app.ingestion.canonical import canonical_url
from app.ingestion.completeness import is_paywall_preview
from app.ingestion.extractor import ExtractionFailedError, extract_content
from app.ingestion.tidy import tidy_content
from app.ingestion.fetcher import (
    FetchBlockedError,
    FetchError,
    FetchTimeoutError,
    LoginRequiredError,
    fetch_page,
)
from app.ingestion.title import extract_title
from app.providers.base import (
    ProviderConfigError,
    ProviderError,
    ProviderMissingError,
    ProviderTimeoutError,
)
from app.providers.factory import build_provider
from app.repositories.config_repository import (
    ConfigError,
    load_config,
    load_site_cookies,
)
from app.repositories.source_repository import (
    append_conversation_turn,
    append_highlight,
    create_conversation,
    create_source,
    create_source_from_url,
    delete_conversation,
    delete_source,
    find_duplicate_highlight,
    find_duplicate_source,
    SourceRecord,
    find_source_by_canonical_url,
    get_source,
    list_conversations,
    list_sources,
    mark_feedback_promoted,
    mark_source_read,
    read_analysis,
    read_conversation,
    read_feedback,
    read_highlights,
    read_source_type,
    read_source_url,
    update_highlight_note,
    upsert_feedback,
)
from app.schemas.agent import AgentErrorResponse
from app.schemas.analysis import AnalysisResult, Concept
from app.schemas.chat import ChatRequest, ChatTurn, Conversation, ConversationSummary, DeleteConversationResponse
from app.schemas.feedback import FeedbackEntry, FeedbackHistory, FeedbackRequest
from app.schemas.graph import HighlightProcessResult
from app.schemas.highlight import Highlight, HighlightCreateRequest, HighlightHistory, HighlightUpdateRequest
from app.schemas.reading_state import ReadingState
from app.schemas.source import (
    SourceCreateRequest,
    SourceDetailResponse,
    SourcePreviewResponse,
    SourceSummaryResponse,
    TriagePreviewResponse,
)

router = APIRouter(prefix="/sources", tags=["sources"])
logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _error_response(status_code: int, error_type: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=AgentErrorResponse(error_type=error_type, message=message).model_dump(),
    )


# find_duplicate_source's check and the slow fetch/extract/write sequence that
# follows it are not atomic against each other: two overlapping requests for
# the same URL (or the same pasted text) can both pass the dedup check before
# either has written meta.json, producing duplicate source directories for
# the identical content. Confirmed live (see todo.md, 2026-09-11) — a slow
# create request left a wide-enough window for a retry click to sail through.
# Serialize create requests per dedup key with a plain in-process lock: the
# endpoint runs sync, so FastAPI executes it in a worker thread, and blocking
# that thread is fine — a second request for the same key just waits for the
# first to finish, then re-runs find_duplicate_source and finds what the
# first request created.
#
# The key is scoped by data_root (get_data_root() can return a different
# path per request, notably across tests) so two requests against different
# libraries never serialize against — or "find" — each other. For the
# pasted-text branch the key is a hash of the *stripped* content rather than
# the raw string, matching find_duplicate_source's own
# `content.strip() == content.strip()` comparison (so whitespace-only
# differences still serialize against each other) and keeping each dict
# entry small regardless of how long the pasted text is.
#
# One Lock per key, never removed — negligible memory at this app's
# personal-library scale (one small key + Lock per unique URL/text ever
# submitted), not worth an eviction scheme.
_dedup_locks: dict[str, threading.Lock] = {}
_dedup_locks_guard = threading.Lock()


def _lock_for_dedup_key(data_root: Path, key: str) -> threading.Lock:
    scoped_key = f"{data_root}:{key}"
    with _dedup_locks_guard:
        lock = _dedup_locks.get(scoped_key)
        if lock is None:
            lock = threading.Lock()
            _dedup_locks[scoped_key] = lock
        return lock


def _content_dedup_key(content: str) -> str:
    return hashlib.sha256(content.strip().encode("utf-8")).hexdigest()


@router.post("", response_model=SourceDetailResponse)
def create_source_endpoint(payload: SourceCreateRequest):
    data_root = get_data_root()

    if payload.url:
        with _lock_for_dedup_key(data_root, payload.url):
            response = _create_source_from_url(data_root, payload)
        if isinstance(response, SourceDetailResponse) and not response.duplicate:
            analyze_in_background(data_root, response.id)
        return response

    if not payload.title or payload.content is None:
        raise HTTPException(
            status_code=400, detail="Both 'title' and 'content' are required when 'url' is not provided"
        )

    with _lock_for_dedup_key(data_root, _content_dedup_key(payload.content)):
        existing = find_duplicate_source(data_root, content=payload.content)
        if existing is not None:
            return _duplicate_response(data_root, existing)

        record = create_source(data_root, title=payload.title, content=payload.content)
        analyze_in_background(data_root, record.id)
        return SourceDetailResponse(
            id=record.id, title=record.title, created_at=record.created_at, content=record.content, analysis=None,
            read_at=None,
        )


def _duplicate_response(data_root: Path, existing: SourceRecord) -> SourceDetailResponse:
    """An already-saved source returned in place of creating a new one."""
    return SourceDetailResponse(
        id=existing.id, title=existing.title, created_at=existing.created_at, content=existing.content,
        analysis=read_analysis(data_root, existing.id), read_at=existing.read_at, source_url=existing.source_url,
        preview_only=existing.preview_only, duplicate=True,
    )


def _create_source_from_url(data_root: Path, payload: SourceCreateRequest) -> SourceDetailResponse | JSONResponse:
    """The URL-ingestion branch of create_source_endpoint, called while holding
    that URL's dedup lock (see _lock_for_dedup_key) so the check-then-create
    sequence below is atomic against a concurrent request for the same URL."""
    # Check before fetching, not after: this both avoids a wasted
    # fetch+extraction round-trip for a URL already in the library, and
    # is the first guard against ingesting the same page twice (see
    # find_duplicate_source's docstring for the matching rule); the
    # canonical-URL check after the fetch is the second.
    existing = find_duplicate_source(data_root, url=payload.url)
    if existing is not None:
        return _duplicate_response(data_root, existing)
    if payload.html:
        # Pre-fetched by a caller that already has the rendered page in hand (e.g. the
        # browser extension), so it can bypass server-side fetch entirely — this is how
        # login-walled/JS-rendered pages get captured without needing cookie replay.
        html, final_url = payload.html, payload.url
    else:
        try:
            html, final_url = fetch_page(payload.url, load_site_cookies(data_root))
        except LoginRequiredError as exc:
            logger.warning("Ingestion login_required url=%s", payload.url)
            return _error_response(400, "login_required", str(exc))
        except FetchBlockedError as exc:
            logger.warning("Ingestion blocked url=%s", payload.url)
            return _error_response(400, "blocked", str(exc))
        except FetchTimeoutError as exc:
            logger.warning("Ingestion fetch timeout url=%s", payload.url)
            return _error_response(504, "timeout", str(exc))
        except FetchError as exc:
            logger.warning("Ingestion fetch error url=%s type=%s", payload.url, type(exc).__name__)
            return _error_response(502, "error", str(exc))

    title = extract_title(html, payload.url)

    # Two links to one article (a newsletter's short link and the full one, each with its
    # own tracking query) pass the raw-URL check above, so check again on the page's
    # canonical URL: after the fetch, before the expensive extraction. Skipped when the fetch
    # ended on another host: that is usually a login/consent wall many articles redirect to,
    # whose one shared canonical would make each later article a "duplicate" of the first.
    if urlsplit(final_url).hostname == urlsplit(payload.url).hostname:
        existing = find_source_by_canonical_url(data_root, canonical_url(html, final_url))
        if existing is not None:
            return _duplicate_response(data_root, existing)

    try:
        content = extract_content(html, payload.url, data_root)
    except ConfigError as exc:
        return _error_response(400, "config", str(exc))
    except ProviderMissingError as exc:
        return _error_response(400, "missing", str(exc))
    except ProviderConfigError as exc:
        return _error_response(400, "config", str(exc))
    except ProviderTimeoutError as exc:
        logger.warning("Ingestion extraction provider timeout url=%s", payload.url)
        return _error_response(504, "timeout", str(exc))
    except ProviderError as exc:
        logger.warning(
            "Ingestion extraction provider error url=%s type=%s", payload.url, type(exc).__name__
        )
        return _error_response(502, "error", str(exc))
    except ExtractionFailedError as exc:
        logger.warning("Ingestion extraction found no content url=%s", payload.url)
        return _error_response(422, "no_content", str(exc))

    content = tidy_content(content, title, data_root)

    try:
        record = create_source_from_url(data_root, payload.url, title, html, content)
    except OSError as exc:
        logger.exception("Failed to persist source for url=%s", payload.url)
        return _error_response(500, "storage", f"Failed to save source: {exc}")
    # A freshly ingested source has never been analyzed yet, so analysis is None.
    return SourceDetailResponse(
        id=record.id, title=record.title, created_at=record.created_at, content=record.content, analysis=None,
        preview_only=is_paywall_preview(html, content),
    )


@router.post("/preview-triage", response_model=TriagePreviewResponse)
def preview_triage_endpoint(payload: SourceCreateRequest):
    data_root = get_data_root()

    if not payload.url or not payload.html:
        return _error_response(400, "invalid", "Both 'url' and 'html' are required")

    # Same dedup lookup /sources does, run first so a page already in the
    # library never pays for extraction or an LLM call just to be told
    # what the user's about to find out anyway (it's already saved).
    existing = find_duplicate_source(data_root, url=payload.url)
    if existing is not None:
        return TriagePreviewResponse(duplicate=True, id=existing.id, title=existing.title, triage=None)

    # Match create_source_endpoint's URL branch exactly: it always calls
    # extract_title(html, url) and never trusts a caller-supplied title, so
    # this preview must triage under the same title an eventual save would
    # use rather than the extension's raw document.title.
    title = extract_title(payload.html, payload.url)

    # Config errors are a client-fixable setup problem, checked before any
    # extraction/provider work starts — same separation as analyze_source_endpoint.
    try:
        config = load_config(data_root)
    except ConfigError as exc:
        return _error_response(400, "config", str(exc))

    try:
        content = extract_content(payload.html, payload.url, data_root)
    except ConfigError as exc:
        return _error_response(400, "config", str(exc))
    except ProviderMissingError as exc:
        return _error_response(400, "missing", str(exc))
    except ProviderConfigError as exc:
        return _error_response(400, "config", str(exc))
    except ProviderTimeoutError as exc:
        logger.warning("Preview-triage extraction provider timeout url=%s", payload.url)
        return _error_response(504, "timeout", str(exc))
    except ProviderError as exc:
        logger.warning("Preview-triage extraction provider error url=%s type=%s", payload.url, type(exc).__name__)
        return _error_response(502, "error", str(exc))
    except ExtractionFailedError as exc:
        logger.warning("Preview-triage extraction found no content url=%s", payload.url)
        return _error_response(422, "no_content", str(exc))

    state: AnalysisState = {"title": title, "content": content, "config": config, "data_root": data_root}
    try:
        result = run_triage(state)
    except ProviderMissingError as exc:
        return _error_response(400, "missing", str(exc))
    except ProviderConfigError as exc:
        return _error_response(400, "config", str(exc))

    triage = result.get("triage")
    if triage is None:
        logger.warning("Preview-triage failed url=%s", payload.url)
        return _error_response(502, "error", result.get("triage_error") or "Triage failed")

    # Deliberately no write to data_root anywhere above — this endpoint is a
    # preview: no meta.json, no source directory, nothing persisted.
    return TriagePreviewResponse(duplicate=False, triage=triage)


@router.get("", response_model=list[SourceSummaryResponse])
def list_sources_endpoint() -> list[SourceSummaryResponse]:
    records = list_sources(get_data_root())
    return [
        SourceSummaryResponse(
            id=r.id, title=r.title, created_at=r.created_at, read_at=r.read_at, preview_only=r.preview_only
        ) for r in records
    ]


@router.get("/{source_id}", response_model=SourceDetailResponse)
def get_source_endpoint(source_id: str) -> SourceDetailResponse:
    data_root = get_data_root()
    record = get_source(data_root, source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Source not found")
    # analysis.json may not exist yet (source never analyzed) or may hold a
    # partial result (some fields failed) — read_analysis returns None or an
    # AnalysisResult with the *_error fields set accordingly in either case.
    analysis = read_analysis(data_root, source_id)
    return SourceDetailResponse(
        id=record.id, title=record.title, created_at=record.created_at, content=record.content, analysis=analysis,
        read_at=record.read_at, source_url=record.source_url, preview_only=record.preview_only,
    )


@router.get("/{source_id}/preview", response_model=SourcePreviewResponse)
def get_source_preview_endpoint(source_id: str) -> SourcePreviewResponse:
    data_root = get_data_root()
    record = get_source(data_root, source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Source not found")
    source_type = read_source_type(data_root, source_id) or "text"
    if source_type == "html":
        # html sources get an AI-generated digest summary; the note itself may
        # be long/unstructured, so we don't fall back to raw content here.
        analysis = read_analysis(data_root, source_id)
        preview_text = analysis.digest.summary if analysis and analysis.digest else "Not analyzed yet."
    else:
        # text sources are already the user's own concise note — summarizing
        # it would add no value, so the preview is the raw content. Strip the
        # trailing newline content.md always gets written with (see
        # create_source), matching how other endpoints treat record.content.
        preview_text = record.content.strip()
    return SourcePreviewResponse(id=record.id, title=record.title, type=source_type, preview_text=preview_text)


@router.post("/{source_id}/read", response_model=ReadingState)
def mark_source_read_endpoint(source_id: str) -> ReadingState:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return mark_source_read(data_root, source_id)


@router.delete("/{source_id}", status_code=204)
def delete_source_endpoint(source_id: str):
    data_root = get_data_root()
    if not delete_source(data_root, source_id):
        raise HTTPException(status_code=404, detail="Source not found")
    # Clean up graph provenance referencing the deleted source, so no row in
    # concept_sources/concept_highlights survives pointing at a source_id
    # that no longer exists — an orphaned row like that previously made a
    # wiki page's "Sources" citation fall back to a bare hex id (found live,
    # 2026-09-10). No-op if graph.db doesn't exist yet (nothing to clean).
    db_path = graph_db_path(data_root)
    if db_path.exists():
        delete_concept_sources_for_source(db_path, source_id)
        delete_concept_highlights_for_source(db_path, source_id)


@router.post("/{source_id}/analyze", response_model=AnalysisResult)
def analyze_source_endpoint(source_id: str):
    data_root = get_data_root()

    record = get_source(data_root, source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Source not found")

    # Setup problems (missing/invalid config.json, CLI not on PATH, bad API
    # key) are client-fixable and no retry can help, so they're 400s; every
    # in-graph failure is reported per field inside the 200 result instead.
    try:
        return analyze_source(data_root, record)
    except ConfigError as exc:
        return _error_response(400, "config", str(exc))
    except ProviderMissingError as exc:
        return _error_response(400, "missing", str(exc))
    except ProviderConfigError as exc:
        return _error_response(400, "config", str(exc))


def _resolve_conversation_id(data_root, source_id: str, conversation_id: str | None) -> str:
    """A source always has at least one conversation. When the caller doesn't
    pin a specific one (conversation_id is None), fall back to the first —
    this keeps the pre-multi-thread GET/POST /chat behavior working as
    "the" chat for callers that don't know about threads yet."""
    if conversation_id is not None:
        return conversation_id
    return list_conversations(data_root, source_id)[0].id


@router.get("/{source_id}/chats", response_model=list[ConversationSummary])
def list_conversations_endpoint(source_id: str) -> list[ConversationSummary]:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")
    conversations = list_conversations(data_root, source_id)
    return [
        ConversationSummary(
            id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at, turn_count=len(c.turns)
        )
        for c in conversations
    ]


@router.post("/{source_id}/chats", response_model=ConversationSummary)
def create_conversation_endpoint(source_id: str) -> ConversationSummary:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")
    conversation = create_conversation(data_root, source_id)
    return ConversationSummary(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        turn_count=0,
    )


@router.delete("/{source_id}/chats/{conversation_id}", response_model=DeleteConversationResponse)
def delete_conversation_endpoint(source_id: str, conversation_id: str) -> DeleteConversationResponse:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")

    was_last_conversation = len(list_conversations(data_root, source_id)) == 1
    if not delete_conversation(data_root, source_id, conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not was_last_conversation:
        return DeleteConversationResponse(replacement=None)

    # A source must always have at least one thread — list_conversations
    # auto-creates a replacement the moment zero remain. Surface it here so
    # the frontend can switch straight to it instead of a second round trip.
    c = list_conversations(data_root, source_id)[0]
    return DeleteConversationResponse(
        replacement=ConversationSummary(
            id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at, turn_count=0
        )
    )


@router.get("/{source_id}/chat", response_model=Conversation)
def get_chat_endpoint(source_id: str, conversation_id: str | None = None) -> Conversation:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")
    resolved_id = _resolve_conversation_id(data_root, source_id, conversation_id)
    conversation = read_conversation(data_root, source_id, resolved_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


@router.post("/{source_id}/chat")
def post_chat_endpoint(source_id: str, payload: ChatRequest, conversation_id: str | None = None):
    data_root = get_data_root()
    record = get_source(data_root, source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Source not found")

    resolved_id = _resolve_conversation_id(data_root, source_id, conversation_id)
    if read_conversation(data_root, source_id, resolved_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Only a missing config.json can be checked before the SSE response starts.
    # ProviderMissingError/ProviderConfigError only actually raise once
    # stream_complete() is called, which happens lazily inside the generator
    # below — by then the response's 200 status is already committed, so
    # those surface as a mid-stream `event: error` frame instead (see
    # docs/superpowers/specs/2026-07-29-chat-copilot-design.md Error Handling).
    try:
        config = load_config(data_root)
    except ConfigError as exc:
        return _error_response(400, "config", str(exc))

    provider = build_provider(config, data_root)
    analysis = read_analysis(data_root, source_id)
    history = read_conversation(data_root, source_id, resolved_id)
    now = _now_iso()

    prompt = build_chat_prompt(
        content=record.content,
        analysis=analysis,
        history=history.turns,
        attached_highlight=payload.attached_highlight,
        message=payload.message,
    )

    append_conversation_turn(
        data_root,
        source_id,
        resolved_id,
        ChatTurn(
            role="user",
            content=payload.message,
            attached_highlight=payload.attached_highlight,
            created_at=now,
        ),
    )

    def event_stream():
        collected = ""
        try:
            for chunk in provider.stream_complete(prompt):
                collected += chunk
                yield f"data: {json.dumps({'text': chunk})}\n\n"
        except ProviderError as exc:
            logger.warning(
                "Chat stream provider error source_id=%s type=%s", source_id, type(exc).__name__
            )
            append_conversation_turn(
                data_root,
                source_id,
                resolved_id,
                ChatTurn(role="assistant", content=collected, truncated=True, created_at=_now_iso()),
            )
            yield f"event: error\ndata: {json.dumps({'message': str(exc)})}\n\n"
            return

        append_conversation_turn(
            data_root,
            source_id,
            resolved_id,
            ChatTurn(role="assistant", content=collected, created_at=_now_iso()),
        )
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/{source_id}/highlights", response_model=HighlightHistory)
def get_highlights_endpoint(source_id: str) -> HighlightHistory:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return read_highlights(data_root, source_id)


@router.post("/{source_id}/highlights", response_model=HighlightProcessResult)
def post_highlight_endpoint(source_id: str, payload: HighlightCreateRequest):
    data_root = get_data_root()
    record = get_source(data_root, source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Source not found")

    # Same source_quote + note pair already saved for this source (e.g. an
    # accidental double-submit from the UI): return it as-is rather than
    # creating a second highlights.json row and re-running the concept-graph
    # extraction pipeline, which would also add a duplicate provenance link.
    existing = find_duplicate_highlight(data_root, source_id, payload.source_quote, payload.note)
    if existing is not None:
        return HighlightProcessResult(highlight=existing, duplicate=True)

    highlight = Highlight(
        id=f"h_{uuid.uuid4().hex[:10]}",
        source_quote=payload.source_quote,
        note=payload.note,
        source_title=record.title,
        source_url=read_source_url(data_root, source_id),
        created_at=_now_iso(),
    )
    # The highlight itself always persists, even if extraction below fails —
    # a saved highlight with a failed extraction is a visible, valid state
    # (extraction_error in the response), never a silently-dropped one.
    append_highlight(data_root, source_id, highlight)

    try:
        llm_provider, embeddings_api_key, brave_api_key, embeddings_model = load_llm_and_embeddings(data_root)
    except ConfigError as exc:
        return HighlightProcessResult(highlight=highlight, extraction_error=str(exc))

    return process_highlight(
        data_root, source_id, highlight, llm_provider, embeddings_api_key,
        brave_api_key=brave_api_key, embeddings_model=embeddings_model,
    )


@router.patch("/{source_id}/highlights/{highlight_id}", response_model=HighlightProcessResult)
def patch_highlight_endpoint(source_id: str, highlight_id: str, payload: HighlightUpdateRequest):
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")

    updated = update_highlight_note(data_root, source_id, highlight_id, payload.note)
    if updated is None:
        raise HTTPException(status_code=404, detail="Highlight not found")

    # A changed note is a new signal worth re-processing (Decision 6): clear this
    # highlight's old provenance links first so re-extraction starts clean,
    # rather than accumulating links to concepts its previous note produced.
    # init_db is called here too (not just inside process_highlight below)
    # because the original POST may have hit a ConfigError before ever reaching
    # process_highlight, leaving graph.db uninitialized — this delete would
    # otherwise fail with "no such table" on that path.
    db_path = graph_db_path(data_root)
    init_db(db_path)
    delete_concept_highlights_for_highlight(db_path, highlight_id)

    try:
        llm_provider, embeddings_api_key, brave_api_key, embeddings_model = load_llm_and_embeddings(data_root)
    except ConfigError as exc:
        return HighlightProcessResult(highlight=updated, extraction_error=str(exc))

    return process_highlight(
        data_root, source_id, updated, llm_provider, embeddings_api_key,
        brave_api_key=brave_api_key, embeddings_model=embeddings_model,
    )


@router.get("/{source_id}/feedback", response_model=FeedbackHistory)
def get_feedback_endpoint(source_id: str) -> FeedbackHistory:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return read_feedback(data_root, source_id)


@router.put("/{source_id}/feedback", response_model=FeedbackEntry)
def put_feedback_endpoint(source_id: str, payload: FeedbackRequest) -> FeedbackEntry:
    data_root = get_data_root()
    if get_source(data_root, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return upsert_feedback(
        data_root, source_id, kind=payload.kind, section=payload.section,
        content=payload.content, term=payload.term, rating=payload.rating,
    )


@router.post("/{source_id}/feedback/{feedback_id}/promote", response_model=HighlightProcessResult)
def promote_feedback_endpoint(source_id: str, feedback_id: str):
    data_root = get_data_root()
    record = get_source(data_root, source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Source not found")

    entry = next((e for e in read_feedback(data_root, source_id).entries if e.id == feedback_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Feedback entry not found")
    if entry.rating != "up":
        raise HTTPException(status_code=400, detail="Feedback entry must be thumbs-up before promoting")
    if entry.promoted:
        raise HTTPException(status_code=400, detail="Feedback entry already promoted")

    # Same reuse-vs-reprocess precedent as post_highlight_endpoint: if this
    # feedback's content exactly matches an already-saved highlight, that
    # highlight has already been through the concept-graph pipeline (or its
    # failure is already reflected in graph.db's provenance). Re-running
    # process_highlight/promote_concept here would call link_concept_highlight
    # again for the same (concept_id, source_id, highlight_id) — concept_highlights
    # has no unique constraint, so that's a silent duplicate provenance row at
    # best, and a genuine duplicate concept node at worst if the LLM dedup judge
    # nondeterministically returns "new" on a second call with identical input.
    existing_highlight = find_duplicate_highlight(data_root, source_id, entry.content, note=None)
    if existing_highlight is not None:
        mark_feedback_promoted(data_root, source_id, feedback_id)
        return HighlightProcessResult(highlight=existing_highlight, duplicate=True)

    highlight = Highlight(
        id=f"h_{uuid.uuid4().hex[:10]}",
        source_quote=entry.content,
        note=None,
        source_title=record.title,
        source_url=read_source_url(data_root, source_id),
        created_at=_now_iso(),
    )
    append_highlight(data_root, source_id, highlight)

    # The highlight always persists (and feedback is marked promoted below)
    # regardless of what happens next — matches post_highlight_endpoint's
    # existing "the highlight itself always persists even if extraction
    # fails" precedent. Promoting is a one-way user action; a downstream
    # provider hiccup shouldn't leave the button re-offering "promote" forever.
    try:
        llm_provider, embeddings_api_key, brave_api_key, embeddings_model = load_llm_and_embeddings(data_root)
    except ConfigError as exc:
        mark_feedback_promoted(data_root, source_id, feedback_id)
        return HighlightProcessResult(highlight=highlight, extraction_error=str(exc))

    if entry.kind == "concept":
        concept = Concept(id="promoted", term=entry.term, definition=entry.content)
        result = promote_concept(
            data_root, source_id, highlight, concept, llm_provider, embeddings_api_key,
            brave_api_key=brave_api_key, embeddings_model=embeddings_model,
        )
    else:
        result = process_highlight(
            data_root, source_id, highlight, llm_provider, embeddings_api_key,
            brave_api_key=brave_api_key, embeddings_model=embeddings_model,
        )

    mark_feedback_promoted(data_root, source_id, feedback_id)
    return result
