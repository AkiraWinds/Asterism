"""Source CRUD and analysis read/write operations for the library."""

import json
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.ingestion.canonical import canonical_url
from app.ingestion.completeness import is_paywall_preview
from app.schemas.analysis import AnalysisResult
from app.schemas.chat import ChatHistory, ChatTurn, Conversation
from app.schemas.feedback import FeedbackEntry, FeedbackHistory
from app.schemas.highlight import Highlight, HighlightHistory
from app.schemas.reading_state import ReadingState


@dataclass
class SourceRecord:
    id: str
    title: str
    created_at: str
    content: str
    read_at: str | None = None
    source_url: str | None = None
    # Only a paywall preview of the article was saved (see is_paywall_preview).
    preview_only: bool = False


def _is_preview_only(source_dir: Path, meta: dict, content: str) -> bool:
    """Derived on read from the saved page and its extracted text, so it needs
    no stored state and is right for sources saved before it existed."""
    original = source_dir / (meta.get("original_file") or "")
    if original.suffix != ".html" or not original.is_file():
        return False
    return is_paywall_preview(original.read_text(errors="replace"), content)


def _read_body(content_path: Path) -> str:
    raw = content_path.read_text()
    return raw.split("---", 2)[-1].lstrip("\n") if raw.startswith("---") else raw


def _write_source(data_root: Path, meta: dict, content: str, html: str | None = None) -> SourceRecord:
    """Create a library source directory from its meta, content and optional
    original HTML. The writes are a mini-transaction: a partial write (e.g.
    disk full mid-sequence) must not leave a directory that only has
    meta.json, which the file-existence status model reads as "Processing"
    forever with no way to surface the failure."""
    source_id = uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    title = meta["original_title"]
    source_dir = data_root / "library" / source_id
    source_dir.mkdir(parents=True, exist_ok=True)
    try:
        (source_dir / "meta.json").write_text(
            json.dumps({"id": source_id, "created_at": created_at, **meta}, indent=2), encoding="utf-8"
        )
        if html is not None:
            (source_dir / "original.html").write_text(html, encoding="utf-8")
        (source_dir / "content.md").write_text(f'---\ntitle: {json.dumps(title)}\n---\n\n{content}\n', encoding="utf-8")
    except OSError as exc:
        try:
            (source_dir / "error.txt").write_text(f"Failed to write source files: {exc}")
        except OSError:
            shutil.rmtree(source_dir, ignore_errors=True)
        raise

    return SourceRecord(id=source_id, title=title, created_at=created_at, content=content)


def create_source(data_root: Path, title: str, content: str, source_url: str | None = None) -> SourceRecord:
    """A text source. source_url is set only for an excerpt saved in place of
    a page that couldn't be fetched (the Radar add fallback): it lets the
    library link back and keeps Radar from recommending the page again, but
    find_duplicate_source ignores it so the full page can still be captured."""
    meta = {"type": "text", "original_title": title}
    if source_url:
        meta["source_url"] = source_url
    return _write_source(data_root, meta, content)


def create_source_from_url(
    data_root: Path, url: str, title: str, html: str, content: str
) -> SourceRecord:
    meta = {"type": "html", "original_title": title, "source_url": url, "original_file": "original.html"}
    return _write_source(data_root, meta, content, html)


def list_sources(data_root: Path) -> list[SourceRecord]:
    library_dir = data_root / "library"
    if not library_dir.exists():
        return []

    records = []
    for source_dir in library_dir.iterdir():
        meta_path = source_dir / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        reading_state = read_reading_state(data_root, meta["id"])
        content_path = source_dir / "content.md"
        records.append(
            SourceRecord(
                id=meta["id"],
                title=meta["original_title"],
                created_at=meta["created_at"],
                content="",
                read_at=reading_state.read_at if reading_state else None,
                preview_only=content_path.exists() and _is_preview_only(source_dir, meta, _read_body(content_path)),
            )
        )
    records.sort(key=lambda r: r.created_at, reverse=True)
    return records


def get_source(data_root: Path, source_id: str) -> SourceRecord | None:
    library_dir = data_root / "library"
    source_dir = library_dir / source_id

    resolved_source_dir = source_dir.resolve()
    resolved_library_dir = library_dir.resolve()
    if not resolved_source_dir.is_relative_to(resolved_library_dir):
        return None

    meta_path = source_dir / "meta.json"
    content_path = source_dir / "content.md"
    if not meta_path.exists() or not content_path.exists():
        return None

    meta = json.loads(meta_path.read_text())
    body = _read_body(content_path)

    reading_state = read_reading_state(data_root, source_id)
    return SourceRecord(
        id=meta["id"],
        title=meta["original_title"],
        created_at=meta["created_at"],
        content=body,
        read_at=reading_state.read_at if reading_state else None,
        source_url=meta.get("source_url"),
        preview_only=_is_preview_only(source_dir, meta, body),
    )


def delete_source(data_root: Path, source_id: str) -> bool:
    """Delete a source's entire directory. Returns False (no-op) if the source
    doesn't exist or source_id resolves outside library_dir."""
    library_dir = data_root / "library"
    source_dir = library_dir / source_id

    resolved_source_dir = source_dir.resolve()
    resolved_library_dir = library_dir.resolve()
    if not resolved_source_dir.is_relative_to(resolved_library_dir):
        return False

    if not (source_dir / "meta.json").exists():
        return False

    shutil.rmtree(source_dir)
    return True


def write_analysis(data_root: Path, source_id: str, result: AnalysisResult) -> None:
    """Write an AnalysisResult to analysis.json in the source directory."""
    source_dir = data_root / "library" / source_id
    (source_dir / "analysis.json").write_text(result.model_dump_json(indent=2))


def read_analysis(data_root: Path, source_id: str) -> AnalysisResult | None:
    """Read and parse analysis.json if it exists, else return None."""
    analysis_path = data_root / "library" / source_id / "analysis.json"
    if not analysis_path.exists():
        return None
    return AnalysisResult.model_validate_json(analysis_path.read_text())


def list_analysis_summaries(data_root: Path, exclude_id: str) -> list[dict]:
    """Return list of analyzed sources with their id, title, and digest summary.

    Filters to include only sources that have both meta.json and analysis.json,
    and excludes the source with ID matching exclude_id.
    """
    library_dir = data_root / "library"
    if not library_dir.exists():
        return []

    summaries = []
    for source_dir in library_dir.iterdir():
        if source_dir.name == exclude_id:
            continue
        meta_path = source_dir / "meta.json"
        analysis_path = source_dir / "analysis.json"
        if not meta_path.exists() or not analysis_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        analysis = AnalysisResult.model_validate_json(analysis_path.read_text())
        # Skip if no digest was analyzed
        if analysis.digest is None:
            continue
        summaries.append({"id": meta["id"], "title": meta["original_title"], "summary": analysis.digest.summary})
    return summaries


def list_analysis_claims(data_root: Path, source_ids: list[str]) -> list[dict]:
    """Return list of sources with claims for each ID in source_ids.

    For each requested source_id, includes it only if it has both meta.json and
    analysis.json with at least one claim. Returns dicts with id, title, and claims.
    """
    library_dir = data_root / "library"
    results = []
    for source_id in source_ids:
        source_dir = library_dir / source_id
        meta_path = source_dir / "meta.json"
        analysis_path = source_dir / "analysis.json"
        if not meta_path.exists() or not analysis_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        analysis = AnalysisResult.model_validate_json(analysis_path.read_text())
        # Skip sources with no claims
        if not analysis.claims:
            continue
        results.append({"id": meta["id"], "title": meta["original_title"], "claims": analysis.claims})
    return results


def _chat_dir(data_root: Path, source_id: str) -> Path:
    return data_root / "library" / source_id / "chat"


def _conversation_path(data_root: Path, source_id: str, conversation_id: str) -> Path | None:
    """Resolve a conversation's file path, guarding against a conversation_id
    that escapes the chat directory (same pattern as get_source's library_dir
    guard)."""
    chat_dir = _chat_dir(data_root, source_id)
    path = chat_dir / f"{conversation_id}.json"
    if not path.resolve().is_relative_to(chat_dir.resolve()):
        return None
    return path


def _migrate_legacy_chat_if_needed(data_root: Path, source_id: str) -> None:
    """One-time migration from the old single library/{id}/chat.json into the
    new library/{id}/chat/{conversation_id}.json layout, run lazily on first
    access rather than at startup. Safe to call repeatedly — a no-op once the
    chat/ directory exists."""
    source_dir = data_root / "library" / source_id
    chat_dir = _chat_dir(data_root, source_id)
    legacy_path = source_dir / "chat.json"
    if chat_dir.exists():
        return

    chat_dir.mkdir(parents=True, exist_ok=True)
    if not legacy_path.exists():
        return

    history = ChatHistory.model_validate_json(legacy_path.read_text())
    now = datetime.now(timezone.utc).isoformat()
    conversation = Conversation(
        id=f"conv_{uuid.uuid4().hex[:10]}",
        title="Chat 1",
        created_at=history.turns[0].created_at if history.turns else now,
        updated_at=now,
        turns=history.turns,
    )
    (chat_dir / f"{conversation.id}.json").write_text(conversation.model_dump_json(indent=2))
    legacy_path.unlink()


def list_conversations(data_root: Path, source_id: str) -> list[Conversation]:
    """List all chat conversations for a source, oldest first. A source
    always has at least one — if none exist yet (brand new source, or all
    were deleted), one is created automatically."""
    _migrate_legacy_chat_if_needed(data_root, source_id)
    chat_dir = _chat_dir(data_root, source_id)
    conversations = [Conversation.model_validate_json(f.read_text()) for f in chat_dir.glob("*.json")]
    conversations.sort(key=lambda c: c.created_at)
    if not conversations:
        conversations = [create_conversation(data_root, source_id, title="Chat 1")]
    return conversations


def create_conversation(data_root: Path, source_id: str, title: str | None = None) -> Conversation:
    _migrate_legacy_chat_if_needed(data_root, source_id)
    chat_dir = _chat_dir(data_root, source_id)
    existing_count = len(list(chat_dir.glob("*.json")))
    now = datetime.now(timezone.utc).isoformat()
    conversation = Conversation(
        id=f"conv_{uuid.uuid4().hex[:10]}",
        title=title or f"Chat {existing_count + 1}",
        created_at=now,
        updated_at=now,
        turns=[],
    )
    (chat_dir / f"{conversation.id}.json").write_text(conversation.model_dump_json(indent=2))
    return conversation


def read_conversation(data_root: Path, source_id: str, conversation_id: str) -> Conversation | None:
    _migrate_legacy_chat_if_needed(data_root, source_id)
    path = _conversation_path(data_root, source_id, conversation_id)
    if path is None or not path.exists():
        return None
    return Conversation.model_validate_json(path.read_text())


def append_conversation_turn(data_root: Path, source_id: str, conversation_id: str, turn: ChatTurn) -> None:
    conversation = read_conversation(data_root, source_id, conversation_id)
    if conversation is None:
        raise ValueError(f"Conversation {conversation_id} not found for source {source_id}")
    conversation.turns.append(turn)
    conversation.updated_at = datetime.now(timezone.utc).isoformat()
    path = _conversation_path(data_root, source_id, conversation_id)
    path.write_text(conversation.model_dump_json(indent=2))


def delete_conversation(data_root: Path, source_id: str, conversation_id: str) -> bool:
    path = _conversation_path(data_root, source_id, conversation_id)
    if path is None or not path.exists():
        return False
    path.unlink()
    return True


def append_highlight(data_root: Path, source_id: str, highlight: Highlight) -> None:
    """Append one highlight to highlights.json, creating the file if it doesn't exist yet."""
    highlights_path = data_root / "library" / source_id / "highlights.json"
    history = read_highlights(data_root, source_id)
    history.highlights.append(highlight)
    highlights_path.write_text(history.model_dump_json(indent=2))


def find_duplicate_highlight(data_root: Path, source_id: str, source_quote: str, note: str | None) -> Highlight | None:
    """Return an existing highlight in this source with the same (source_quote, note)
    pair, or None. Exact match after stripping surrounding whitespace — catches the
    accidental double-submit case (same selection saved twice within seconds), not
    paraphrases or a deliberate re-highlight with a different note."""
    normalized_note = note.strip() if note else None
    for h in read_highlights(data_root, source_id).highlights:
        existing_note = h.note.strip() if h.note else None
        if h.source_quote.strip() == source_quote.strip() and existing_note == normalized_note:
            return h
    return None


def read_highlights(data_root: Path, source_id: str) -> HighlightHistory:
    """Read highlights.json if it exists, else return an empty HighlightHistory."""
    highlights_path = data_root / "library" / source_id / "highlights.json"
    if not highlights_path.exists():
        return HighlightHistory()
    return HighlightHistory.model_validate_json(highlights_path.read_text())


def read_reading_state(data_root: Path, source_id: str) -> ReadingState | None:
    """Read reading_state.json if it exists, else None — absence means unread,
    consistent with this repo's file-existence-inferred-status pattern."""
    path = data_root / "library" / source_id / "reading_state.json"
    if not path.exists():
        return None
    return ReadingState.model_validate_json(path.read_text())


def mark_source_read(data_root: Path, source_id: str) -> ReadingState:
    """Mark a source read, idempotently — if reading_state.json already exists,
    return it unchanged rather than overwriting read_at with a later timestamp
    (a source doesn't get "more read" on a second scroll-to-bottom)."""
    existing = read_reading_state(data_root, source_id)
    if existing is not None:
        return existing
    state = ReadingState(read_at=datetime.now(timezone.utc).isoformat())
    path = data_root / "library" / source_id / "reading_state.json"
    path.write_text(state.model_dump_json(indent=2))
    return state


def find_duplicate_source(data_root: Path, *, url: str | None = None, content: str | None = None) -> SourceRecord | None:
    """Return an existing source with the same source_url (URL ingestion) or the
    same content (pasted-text ingestion), or None. Exactly one of url/content is
    expected, matching the two branches of create_source_endpoint. Exact match
    only (after whitespace-normalization for content) — mirrors
    find_duplicate_highlight/find_feedback_entry's matching rule elsewhere in
    this file: catches an accidental re-paste of the same URL/text, not a
    paraphrase or a deliberate re-capture. Sources still mid-ingestion (no
    content.md yet) are skipped rather than treated as a match."""
    library_dir = data_root / "library"
    if not library_dir.exists():
        return None
    for source_dir in library_dir.iterdir():
        meta_path = source_dir / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        if url is not None:
            # An excerpt-only text source (see create_source) must not stand
            # in for the full page, or it could never be captured later.
            # Nor may a paywall preview, or the full article could never replace it.
            if meta.get("source_url") == url and meta.get("type") != "text":
                record = get_source(data_root, meta["id"])
                if record is not None and not record.preview_only:
                    return record
        elif content is not None:
            record = get_source(data_root, meta["id"])
            if record is not None and record.content.strip() == content.strip():
                return record
    return None


def read_source_url(data_root: Path, source_id: str) -> str | None:
    """Read meta.json's source_url field, present for URL-ingested sources
    (see create_source_from_url) and for excerpts saved in place of a page
    that couldn't be fetched (see create_source) — None for pasted/written text."""
    meta_path = data_root / "library" / source_id / "meta.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text())
    return meta.get("source_url")


def read_source_type(data_root: Path, source_id: str) -> str | None:
    """Read meta.json's `type` field ("html" for URL ingestion via
    create_source_from_url, "text" for plain-text/note creation via
    create_source) — present on every source. Returns None if the source
    doesn't exist. Mirrors read_source_url's single-field read."""
    meta_path = data_root / "library" / source_id / "meta.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text())
    return meta.get("type")


def update_highlight_note(data_root: Path, source_id: str, highlight_id: str, note: str | None) -> Highlight | None:
    """Update one highlight's note in place, returning the updated Highlight,
    or None if no highlight with that id exists. A single editable note field,
    not a growing list of comments (see design doc's Data Model section)."""
    history = read_highlights(data_root, source_id)
    for i, h in enumerate(history.highlights):
        if h.id == highlight_id:
            updated = h.model_copy(update={"note": note})
            history.highlights[i] = updated
            highlights_path = data_root / "library" / source_id / "highlights.json"
            highlights_path.write_text(history.model_dump_json(indent=2))
            return updated
    return None


def read_feedback(data_root: Path, source_id: str) -> FeedbackHistory:
    """Read feedback.json if it exists, else return an empty FeedbackHistory."""
    feedback_path = data_root / "library" / source_id / "feedback.json"
    if not feedback_path.exists():
        return FeedbackHistory()
    return FeedbackHistory.model_validate_json(feedback_path.read_text())


def _write_feedback(data_root: Path, source_id: str, history: FeedbackHistory) -> None:
    feedback_path = data_root / "library" / source_id / "feedback.json"
    feedback_path.write_text(history.model_dump_json(indent=2))


def find_feedback_entry(
    data_root: Path, source_id: str, kind: str, section: str | None, content: str
) -> FeedbackEntry | None:
    """Return the feedback entry matching (kind, section, content) exactly after
    whitespace-normalization, or None. Mirrors find_duplicate_highlight's matching
    rule — feedback is matched by content, not by analysis.json's reanalyze-volatile
    ids (see the design doc's Key Design Decision)."""
    normalized_content = content.strip()
    for entry in read_feedback(data_root, source_id).entries:
        if entry.kind == kind and entry.section == section and entry.content.strip() == normalized_content:
            return entry
    return None


def upsert_feedback(
    data_root: Path, source_id: str, kind: str, section: str | None, content: str,
    term: str | None, rating: str,
) -> FeedbackEntry:
    """Create a new feedback entry for (kind, section, content), or update the
    existing one's rating if it already exists. Returns the entry either way, so
    the caller always has its id."""
    history = read_feedback(data_root, source_id)
    normalized_content = content.strip()
    now = datetime.now(timezone.utc).isoformat()

    # Look for existing entry with matching (kind, section, content)
    for entry in history.entries:
        if entry.kind == kind and entry.section == section and entry.content.strip() == normalized_content:
            # Found existing entry, update it
            entry.rating = rating
            entry.updated_at = now
            if term is not None:
                entry.term = term
            _write_feedback(data_root, source_id, history)
            return entry

    # No existing entry found, create a new one
    entry = FeedbackEntry(
        id=f"fb_{uuid.uuid4().hex[:10]}", kind=kind, section=section, content=content,
        term=term, rating=rating, created_at=now, updated_at=now,
    )
    history.entries.append(entry)
    _write_feedback(data_root, source_id, history)
    return entry


def mark_feedback_promoted(data_root: Path, source_id: str, feedback_id: str) -> FeedbackEntry | None:
    """Set promoted=True/promoted_at on the given feedback entry. Returns the
    updated entry, or None if feedback_id doesn't exist."""
    history = read_feedback(data_root, source_id)
    for entry in history.entries:
        if entry.id == feedback_id:
            entry.promoted = True
            entry.promoted_at = datetime.now(timezone.utc).isoformat()
            _write_feedback(data_root, source_id, history)
            return entry
    return None


def list_source_urls(data_root: Path) -> set[str]:
    """URLs already in the library (meta.json's source_url, when present —
    plain-text sources have none), plus each captured page's canonical URL,
    derived from its original HTML. Used by Radar to avoid recommending
    something already saved, even under a different link."""
    library_dir = data_root / "library"
    if not library_dir.exists():
        return set()

    urls = set()
    for source_dir in library_dir.iterdir():
        meta_path = source_dir / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        url = meta.get("source_url")
        if not url:
            continue
        urls.add(url)
        canonical = _saved_canonical_url(source_dir, meta)
        if canonical:
            urls.add(canonical)
    return urls


def _saved_canonical_url(source_dir: Path, meta: dict) -> str | None:
    """A captured page's canonical URL, derived from its original HTML; None
    for sources with no saved page (pasted text, Radar excerpts)."""
    original = source_dir / (meta.get("original_file") or "")
    if not meta.get("source_url") or original.suffix != ".html" or not original.is_file():
        return None
    return canonical_url(original.read_text(errors="replace"), meta["source_url"])


def find_source_by_canonical_url(data_root: Path, url: str, title: str) -> SourceRecord | None:
    """The saved page whose canonical URL is `url` and title is `title`: the
    same article as a page just fetched through a different link (see
    canonical_url). The title guards against a wall page many articles share
    one canonical URL with. Sources still
    mid-ingestion and paywall previews are skipped, as in find_duplicate_source."""
    library_dir = data_root / "library"
    if not library_dir.exists():
        return None
    for source_dir in library_dir.iterdir():
        meta_path = source_dir / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        if _saved_canonical_url(source_dir, meta) == url:
            record = get_source(data_root, meta["id"])
            if record is not None and record.title == title and not record.preview_only:
                return record
    return None
