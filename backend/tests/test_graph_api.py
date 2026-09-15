# backend/tests/test_graph_api.py
from pathlib import Path

from fastapi.testclient import TestClient

from app.graph_store.store import (
    get_concept,
    get_concept_annotation,
    graph_db_path,
    init_db,
    insert_concept,
    insert_concept_annotation,
    insert_edge,
    insert_review_queue_entry,
    link_concept_highlight,
    list_concept_annotations,
    list_edges,
    list_review_queue,
)
from app.main import app

client = TestClient(app)


def test_get_graph_returns_empty_when_no_db_yet(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    response = client.get("/graph")
    assert response.status_code == 200
    assert response.json() == {"nodes": [], "edges": []}


def test_get_graph_returns_concepts_and_edges(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "RAG", "def", [0.1], False, "2026-07-30T00:00:00Z")

    response = client.get("/graph")

    assert response.status_code == 200
    body = response.json()
    assert body["nodes"][0]["id"] == "c_1"


def test_get_graph_returns_golden_true_for_golden_concept(tmp_path: Path, monkeypatch):
    # Whole-branch review finding #2: ConceptNode gained a `golden` field,
    # and _row_to_concept_dict correctly reads it from the DB, but the
    # GET /graph endpoint's ConceptNode(...) construction never passed
    # `golden=` through — so the API always reported golden=False regardless
    # of the DB value.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "RAG", "def", [0.1], False, "2026-07-30T00:00:00Z", golden=True)
    insert_concept(db_path, "c_2", "Other", "def", [0.2], False, "2026-07-30T00:00:01Z", golden=False)

    response = client.get("/graph")

    assert response.status_code == 200
    nodes_by_id = {n["id"]: n for n in response.json()["nodes"]}
    assert nodes_by_id["c_1"]["golden"] is True
    assert nodes_by_id["c_2"]["golden"] is False


def test_get_review_queue_lists_pending_entries(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-07-30T00:00:00Z")
    insert_concept(db_path, "c_2", "B", "def", [0.2], False, "2026-07-30T00:00:01Z")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "related but distinct", "2026-07-30T00:00:02Z")

    response = client.get("/graph/review-queue")

    assert response.status_code == 200
    assert response.json()[0]["id"] == "rq_1"


def test_resolve_merge_repoints_highlights_and_deletes_candidate(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-07-30T00:00:00Z")
    insert_concept(db_path, "c_2", "B", "def", [0.2], False, "2026-07-30T00:00:01Z")
    link_concept_highlight(db_path, "c_2", "source_a", "h_1")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "related but distinct", "2026-07-30T00:00:02Z")

    response = client.post("/graph/review-queue/rq_1/resolve", json={"action": "merge"})

    assert response.status_code == 200
    assert get_concept(db_path, "c_2") is None
    assert list_review_queue(db_path) == []


def test_resolve_merge_repoints_edges_touching_the_deleted_candidate(tmp_path: Path, monkeypatch):
    # Regression test for a dangling-edge bug: merging used to repoint
    # concept_highlights and delete the candidate concept, but left any
    # `edges` row referencing the candidate as-is — once the candidate row was
    # gone, GET /graph would return an edge pointing at a nonexistent node,
    # which crashes react-force-graph-2d client-side. Edges touching the
    # candidate (in either direction) must be repointed at the surviving
    # concept instead.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-07-30T00:00:00Z")
    insert_concept(db_path, "c_2", "B", "def", [0.2], False, "2026-07-30T00:00:01Z")
    insert_concept(db_path, "c_3", "C", "def", [0.3], False, "2026-07-30T00:00:02Z")
    # c_2 is the merge candidate; c_1 is the surviving/existing concept.
    insert_edge(db_path, "e_1", "c_2", "c_3", "related", "candidate references c_3")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "related but distinct", "2026-07-30T00:00:02Z")

    response = client.post("/graph/review-queue/rq_1/resolve", json={"action": "merge"})

    assert response.status_code == 200
    assert get_concept(db_path, "c_2") is None
    stored_edges = {e["id"]: e for e in list_edges(db_path)}
    assert stored_edges["e_1"]["from_id"] == "c_1"
    assert stored_edges["e_1"]["to_id"] == "c_3"

    # GET /graph must not surface any edge pointing at a deleted node.
    graph = client.get("/graph").json()
    node_ids = {n["id"] for n in graph["nodes"]}
    assert all(e["from_id"] in node_ids and e["to_id"] in node_ids for e in graph["edges"])


def test_get_graph_filters_out_edges_with_dangling_endpoints(tmp_path: Path, monkeypatch):
    # Defensive filter: even if some other path produced a dangling edge,
    # GET /graph must not return it, since react-force-graph-2d crashes on an
    # edge referencing a node id that isn't in the returned node set.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-07-30T00:00:00Z")
    insert_edge(db_path, "e_dangling", "c_1", "c_missing", "related", "dangling")

    response = client.get("/graph")

    assert response.status_code == 200
    body = response.json()
    assert body["edges"] == []


def test_resolve_keep_separate_creates_edge_and_clears_queue(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-07-30T00:00:00Z")
    insert_concept(db_path, "c_2", "B", "def", [0.2], False, "2026-07-30T00:00:01Z")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "related but distinct", "2026-07-30T00:00:02Z")

    response = client.post("/graph/review-queue/rq_1/resolve", json={"action": "keep_separate"})

    assert response.status_code == 200
    graph = client.get("/graph").json()
    assert len(graph["edges"]) == 1
    assert list_review_queue(db_path) == []


def test_resolve_keep_separate_uses_stored_proposed_edge_type(tmp_path: Path, monkeypatch):
    # resolve_review_queue_endpoint's "keep_separate" branch used to hardcode
    # insert_edge(..., "related", ...) regardless of what was actually
    # classified — this must use the entry's own proposed_edge_type instead,
    # otherwise approving a queued "contradicts" entry would silently create
    # a "related" edge and defeat the whole point of force-queuing it.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-07-30T00:00:00Z")
    insert_concept(db_path, "c_2", "B", "def", [0.2], False, "2026-07-30T00:00:01Z")
    insert_review_queue_entry(
        db_path, "rq_1", "c_2", "c_1", "these conflict", "2026-07-30T00:00:02Z",
        proposed_edge_type="contradicts",
    )

    response = client.post("/graph/review-queue/rq_1/resolve", json={"action": "keep_separate"})

    assert response.status_code == 200
    graph = client.get("/graph").json()
    assert graph["edges"][0]["type"] == "contradicts"


def test_resolve_returns_404_for_unknown_entry(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)

    response = client.post("/graph/review-queue/does-not-exist/resolve", json={"action": "merge"})

    assert response.status_code == 404


def test_get_graph_includes_kind_field_on_concept_nodes(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "RAG", "def", [0.1], False, "2026-09-10T00:00:00Z")

    response = client.get("/graph")

    assert response.status_code == 200
    assert response.json()["nodes"][0]["kind"] == "concept"


def test_resolve_merge_with_comment_writes_annotation_on_survivor(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "LLM-as-judge", "def", [0.1], False, "2026-09-11T00:00:00Z")
    insert_concept(db_path, "c_2", "Graders", "def", [0.2], False, "2026-09-11T00:00:01Z")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "same idea", "2026-09-11T00:00:02Z")

    response = client.post(
        "/graph/review-queue/rq_1/resolve",
        json={"action": "merge", "comment": "yes same thing, Graders is just the older name"},
    )

    assert response.status_code == 200
    annotations = list_concept_annotations(db_path, "c_1")
    assert len(annotations) == 1
    assert annotations[0]["related_term"] == "Graders"
    assert annotations[0]["comment"] == "yes same thing, Graders is just the older name"
    assert annotations[0]["decision"] == "merge"


def test_resolve_merge_without_comment_writes_no_annotation(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-09-11T00:00:00Z")
    insert_concept(db_path, "c_2", "B", "def", [0.2], False, "2026-09-11T00:00:01Z")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "same idea", "2026-09-11T00:00:02Z")

    response = client.post("/graph/review-queue/rq_1/resolve", json={"action": "merge"})

    assert response.status_code == 200
    assert list_concept_annotations(db_path, "c_1") == []


def test_resolve_keep_separate_with_comment_writes_symmetric_annotations(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "LLM-as-judge", "def", [0.1], False, "2026-09-11T00:00:00Z")
    insert_concept(db_path, "c_2", "Graders", "def", [0.2], False, "2026-09-11T00:00:01Z")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "related but distinct", "2026-09-11T00:00:02Z")

    response = client.post(
        "/graph/review-queue/rq_1/resolve",
        json={"action": "keep_separate", "comment": "graders can be deterministic, not just LLM-as-judge"},
    )

    assert response.status_code == 200
    candidate_annotations = list_concept_annotations(db_path, "c_2")
    existing_annotations = list_concept_annotations(db_path, "c_1")
    assert len(candidate_annotations) == 1
    assert candidate_annotations[0]["related_term"] == "LLM-as-judge"
    assert len(existing_annotations) == 1
    assert existing_annotations[0]["related_term"] == "Graders"
    assert candidate_annotations[0]["comment"] == existing_annotations[0]["comment"]
    assert candidate_annotations[0]["decision"] == "keep_separate"


def test_resolve_keep_separate_without_comment_writes_no_annotations(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-09-11T00:00:00Z")
    insert_concept(db_path, "c_2", "B", "def", [0.2], False, "2026-09-11T00:00:01Z")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "related but distinct", "2026-09-11T00:00:02Z")

    response = client.post("/graph/review-queue/rq_1/resolve", json={"action": "keep_separate"})

    assert response.status_code == 200
    assert list_concept_annotations(db_path, "c_1") == []
    assert list_concept_annotations(db_path, "c_2") == []


def test_get_concept_annotations_endpoint_lists_by_concept(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-09-11T00:00:00Z")
    insert_concept_annotation(db_path, "ca_1", "c_1", "B", "some comment", "merge", "2026-09-11T00:00:01Z")

    response = client.get("/graph/annotations/c_1")

    assert response.status_code == 200
    assert response.json()[0]["id"] == "ca_1"


def test_patch_annotation_updates_comment(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-09-11T00:00:00Z")
    insert_concept_annotation(db_path, "ca_1", "c_1", "B", "original", "merge", "2026-09-11T00:00:01Z")

    response = client.patch("/graph/annotations/ca_1", json={"comment": "edited"})

    assert response.status_code == 200
    assert response.json()["comment"] == "edited"
    assert get_concept_annotation(db_path, "ca_1")["comment"] == "edited"


def test_patch_annotation_returns_404_for_unknown_id(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)

    response = client.patch("/graph/annotations/does-not-exist", json={"comment": "x"})

    assert response.status_code == 404


def test_delete_annotation_removes_row(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "A", "def", [0.1], False, "2026-09-11T00:00:00Z")
    insert_concept_annotation(db_path, "ca_1", "c_1", "B", "comment", "merge", "2026-09-11T00:00:01Z")

    response = client.delete("/graph/annotations/ca_1")

    assert response.status_code == 200
    assert get_concept_annotation(db_path, "ca_1") is None


def test_delete_annotation_returns_404_for_unknown_id(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)

    response = client.delete("/graph/annotations/does-not-exist")

    assert response.status_code == 404


def test_annotation_survives_a_later_unrelated_merge_of_its_concept(tmp_path: Path, monkeypatch):
    """Whole-branch review Finding 1: an annotation written by one resolution
    must not be orphaned when a LATER, unrelated merge deletes the concept it
    was attached to. Sequence: resolve rq_1 (keep_separate, with a comment) —
    this writes a symmetric annotation pair, one row landing on c_2. Then
    resolve rq_2, an unrelated merge that folds c_2 into c_3. The original
    annotation must now be visible under c_3 (the final survivor), not
    silently vanished with the deleted c_2 row."""
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "LLM-as-judge", "def", [0.1], False, "2026-09-15T00:00:00Z")
    insert_concept(db_path, "c_2", "Graders", "def", [0.2], False, "2026-09-15T00:00:01Z")
    insert_concept(db_path, "c_3", "Evaluation methods", "def", [0.3], False, "2026-09-15T00:00:02Z")
    insert_review_queue_entry(db_path, "rq_1", "c_2", "c_1", "related but distinct", "2026-09-15T00:00:03Z")
    insert_review_queue_entry(db_path, "rq_2", "c_2", "c_3", "same idea after all", "2026-09-15T00:00:04Z")

    first = client.post(
        "/graph/review-queue/rq_1/resolve",
        json={"action": "keep_separate", "comment": "graders can be deterministic, not just LLM-as-judge"},
    )
    assert first.status_code == 200
    # Sanity check: the annotation exists on c_2 before the merge happens.
    assert len(list_concept_annotations(db_path, "c_2")) == 1

    second = client.post("/graph/review-queue/rq_2/resolve", json={"action": "merge"})
    assert second.status_code == 200

    assert get_concept(db_path, "c_2") is None
    assert list_concept_annotations(db_path, "c_2") == []
    survivor_annotations = list_concept_annotations(db_path, "c_3")
    related_terms = {a["related_term"] for a in survivor_annotations}
    assert "LLM-as-judge" in related_terms


def test_resolve_with_comment_after_prior_merge_deleted_referenced_concept(tmp_path: Path, monkeypatch):
    """Whole-branch review Finding 2 regression: resolving rq_1 as a merge
    deletes concept B. A second, still-pending queue entry rq_2 that
    references B (now gone) as its existing_concept_id must not 500 when
    resolved with a comment — it should fall back to the raw concept id as
    the annotation's related_term and still clear the queue entry."""
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_a", "A", "def", [0.1], False, "2026-09-15T00:00:00Z")
    insert_concept(db_path, "c_b", "B", "def", [0.2], False, "2026-09-15T00:00:01Z")
    insert_concept(db_path, "c_c", "C", "def", [0.3], False, "2026-09-15T00:00:02Z")
    insert_review_queue_entry(db_path, "rq_1", "c_b", "c_a", "same idea", "2026-09-15T00:00:03Z")
    insert_review_queue_entry(db_path, "rq_2", "c_c", "c_b", "maybe related", "2026-09-15T00:00:04Z")

    merge_response = client.post("/graph/review-queue/rq_1/resolve", json={"action": "merge"})
    assert merge_response.status_code == 200
    assert get_concept(db_path, "c_b") is None

    resolve_response = client.post(
        "/graph/review-queue/rq_2/resolve",
        json={"action": "keep_separate", "comment": "not sure these are the same"},
    )

    assert resolve_response.status_code == 200
    remaining_ids = {e["id"] for e in list_review_queue(db_path)}
    assert "rq_2" not in remaining_ids
