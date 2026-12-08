# backend/app/routers/graph.py
"""API routes for the Phase 6b concept graph: read-only graph view and the
medium-confidence dedup review queue. See
docs/superpowers/specs/2026-07-30-knowledge-graph-phase6b-design.md.
"""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.core.config import get_data_root
from app.graph_store.store import (
    delete_concept,
    delete_concept_annotation,
    delete_review_queue_entry,
    get_concept,
    get_concept_annotation,
    get_review_queue_entry,
    graph_db_path,
    init_db,
    insert_concept_annotation,
    insert_edge,
    list_concept_annotations,
    list_review_queue,
    repoint_concept_annotations,
    repoint_concept_highlights,
    repoint_edges,
    update_concept_annotation,
)
from app.graph_store.view import build_graph_response
from app.schemas.graph import (
    ConceptAnnotation,
    ConceptAnnotationUpdateRequest,
    GraphResponse,
    ReviewQueueEntry,
    ReviewQueueResolveRequest,
)

router = APIRouter(prefix="/graph", tags=["graph"])


def _ensure_db():
    data_root = get_data_root()
    db_path = graph_db_path(data_root)
    if not db_path.exists():
        init_db(db_path)
    return db_path


@router.get("", response_model=GraphResponse)
def get_graph_endpoint() -> GraphResponse:
    data_root = get_data_root()
    db_path = _ensure_db()
    return build_graph_response(data_root, db_path)


@router.get("/review-queue", response_model=list[ReviewQueueEntry])
def list_review_queue_endpoint() -> list[ReviewQueueEntry]:
    db_path = _ensure_db()
    return [
        ReviewQueueEntry(
            id=e["id"], candidate_concept_id=e["candidate_concept_id"],
            existing_concept_id=e["existing_concept_id"], llm_judgment=e["llm_judgment"],
            proposed_edge_type=e["proposed_edge_type"], created_at=e["created_at"],
        )
        for e in list_review_queue(db_path)
    ]


@router.post("/review-queue/{entry_id}/resolve")
def resolve_review_queue_endpoint(entry_id: str, payload: ReviewQueueResolveRequest):
    db_path = _ensure_db()
    entry = get_review_queue_entry(db_path, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Review queue entry not found")

    # Fetched before either branch mutates the concepts table — the merge
    # branch deletes the candidate row below, so its term must be captured
    # now or it's unrecoverable for the annotation write that follows. Either
    # lookup can legitimately return None: a prior, unrelated merge may have
    # already deleted the concept a still-pending queue entry references (see
    # whole-branch review Finding 2). Fall back to the raw id string as the
    # "term" in that case so the annotation write below never raises — an
    # honest degradation (a raw id instead of a human term) rather than a
    # 500 that leaves the queue entry stuck forever.
    candidate = get_concept(db_path, entry["candidate_concept_id"])
    existing = get_concept(db_path, entry["existing_concept_id"])
    candidate_term = candidate["term"] if candidate else entry["candidate_concept_id"]
    existing_term = existing["term"] if existing else entry["existing_concept_id"]

    if payload.action == "merge":
        repoint_concept_highlights(db_path, entry["candidate_concept_id"], entry["existing_concept_id"])
        repoint_concept_annotations(db_path, entry["candidate_concept_id"], entry["existing_concept_id"])
        repoint_edges(db_path, entry["candidate_concept_id"], entry["existing_concept_id"])
        delete_concept(db_path, entry["candidate_concept_id"])
        if payload.comment:
            insert_concept_annotation(
                db_path, f"ca_{uuid.uuid4().hex[:10]}", entry["existing_concept_id"],
                candidate_term, payload.comment, "merge", datetime.now(timezone.utc).isoformat(),
            )
    else:
        edge_id = f"e_{uuid.uuid4().hex[:10]}"
        insert_edge(
            db_path, edge_id, entry["candidate_concept_id"], entry["existing_concept_id"],
            entry["proposed_edge_type"], entry["llm_judgment"],
        )
        if payload.comment:
            now = datetime.now(timezone.utc).isoformat()
            # Symmetric write — one row per side, both carrying the same comment
            # — so the note resurfaces whenever *either* concept is a party to a
            # future dedup comparison, not only if this exact pair recurs.
            insert_concept_annotation(
                db_path, f"ca_{uuid.uuid4().hex[:10]}", entry["candidate_concept_id"],
                existing_term, payload.comment, "keep_separate", now,
            )
            insert_concept_annotation(
                db_path, f"ca_{uuid.uuid4().hex[:10]}", entry["existing_concept_id"],
                candidate_term, payload.comment, "keep_separate", now,
            )

    delete_review_queue_entry(db_path, entry_id)
    return {"status": "resolved"}


@router.get("/annotations/{concept_id}", response_model=list[ConceptAnnotation])
def list_concept_annotations_endpoint(concept_id: str) -> list[ConceptAnnotation]:
    db_path = _ensure_db()
    return [ConceptAnnotation(**a) for a in list_concept_annotations(db_path, concept_id)]


@router.patch("/annotations/{annotation_id}", response_model=ConceptAnnotation)
def update_concept_annotation_endpoint(annotation_id: str, payload: ConceptAnnotationUpdateRequest) -> ConceptAnnotation:
    db_path = _ensure_db()
    if get_concept_annotation(db_path, annotation_id) is None:
        raise HTTPException(status_code=404, detail="Annotation not found")
    update_concept_annotation(db_path, annotation_id, payload.comment, datetime.now(timezone.utc).isoformat())
    return ConceptAnnotation(**get_concept_annotation(db_path, annotation_id))


@router.delete("/annotations/{annotation_id}")
def delete_concept_annotation_endpoint(annotation_id: str):
    db_path = _ensure_db()
    if get_concept_annotation(db_path, annotation_id) is None:
        raise HTTPException(status_code=404, detail="Annotation not found")
    delete_concept_annotation(db_path, annotation_id)
    return {"status": "deleted"}
