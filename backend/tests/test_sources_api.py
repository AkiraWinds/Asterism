import json
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.graph_store.store import (
    graph_db_path,
    init_db,
    insert_concept,
    link_concept_highlight,
    link_concept_source,
)
from app.ingestion.extractor import ExtractionFailedError
from app.main import app
from app.providers.base import ProviderError, ProviderTimeoutError
from app.repositories.config_repository import ConfigError
from app.wiki.store_reader import get_concept_provenance

client = TestClient(app)



def _patch_fetch(monkeypatch, fetch):
    """Stub the router's fetch with `fetch(url) -> html`, served from the URL asked for."""
    monkeypatch.setattr("app.routers.sources.fetch_page", lambda url, site_cookies=None: (fetch(url), url))

def test_create_and_get_source(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    create_response = client.post("/sources", json={"title": "Test Note", "content": "Body"})
    assert create_response.status_code == 200
    created = create_response.json()
    assert created["title"] == "Test Note"

    get_response = client.get(f"/sources/{created['id']}")
    assert get_response.status_code == 200
    assert get_response.json()["content"].strip() == "Body"
    assert get_response.json()["source_url"] is None


def test_list_sources(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    client.post("/sources", json={"title": "One", "content": "a"})
    client.post("/sources", json={"title": "Two", "content": "b"})

    response = client.get("/sources")
    assert response.status_code == 200
    titles = {item["title"] for item in response.json()}
    assert titles == {"One", "Two"}


def test_create_source_pasting_same_text_twice_returns_existing_source(
    tmp_path: Path, monkeypatch, background_analysis_calls
):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    first = client.post("/sources", json={"title": "Note", "content": "Same body"}).json()
    second = client.post("/sources", json={"title": "Note again", "content": "Same body"}).json()

    assert second["id"] == first["id"]
    assert second["duplicate"] is True

    # No second directory should have been created under library/.
    assert len(list((tmp_path / "library").iterdir())) == 1
    # Analysis is scheduled once, for the new source only, not the duplicate.
    assert background_analysis_calls == [first["id"]]


def test_concurrent_create_source_with_whitespace_differing_content_serializes_correctly(
    tmp_path: Path, monkeypatch
):
    # Regression test: the per-content dedup lock key must be derived from
    # the *stripped* content (matching find_duplicate_source's own
    # content.strip() comparison), not the raw string — otherwise "Same
    # body" and "Same body\n" hash to different lock keys, both requests
    # sail past find_duplicate_source before either writes meta.json, and
    # the exact race this file's URL-based test closes reopens for
    # whitespace-differing pasted text.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    from app.repositories.source_repository import create_source as _real_create_source

    def _slow_create_source(*args, **kwargs):
        # Widen the race window the same way the URL-based test widens it via
        # fetch_url: without this, create_source's plain couple of
        # write_text() calls are fast enough that two threads rarely overlap
        # even pre-fix, making the test unreliable at catching the bug.
        time.sleep(0.2)
        return _real_create_source(*args, **kwargs)

    monkeypatch.setattr("app.routers.sources.create_source", _slow_create_source)

    start = threading.Event()
    results = [None, None]
    contents = ["Same body", "Same body\n"]

    def _post(index):
        start.wait()
        results[index] = client.post(
            "/sources", json={"title": "Note", "content": contents[index]}
        ).json()

    threads = [threading.Thread(target=_post, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    start.set()
    for t in threads:
        t.join(timeout=10)

    assert all(results)
    assert results[0]["id"] == results[1]["id"]
    assert sum(1 for r in results if r.get("duplicate")) == 1
    assert len(list((tmp_path / "library").iterdir())) == 1


def test_create_source_from_url_twice_returns_existing_source_without_refetching(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    fetch_calls = {"n": 0}

    def _fetch(url):
        fetch_calls["n"] += 1
        return "<html><head><title>Fetched Title</title></head><body>hi</body></html>"

    _patch_fetch(monkeypatch, _fetch)
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Extracted body")

    first = client.post("/sources", json={"url": "https://example.com/article"}).json()
    second = client.post("/sources", json={"url": "https://example.com/article"}).json()

    assert second["id"] == first["id"]
    assert second["duplicate"] is True
    # The duplicate check runs before fetch_url, so a re-posted URL never
    # triggers a second fetch.
    assert fetch_calls["n"] == 1
    # The reader links back to the original page.
    assert client.get(f"/sources/{first['id']}").json()["source_url"] == "https://example.com/article"


def test_concurrent_create_source_from_url_does_not_produce_duplicate_directories(tmp_path: Path, monkeypatch):
    # Regression test for the dedup race: find_duplicate_source's check ran
    # before the slow fetch/extract/write sequence, so two overlapping
    # requests for the same URL both passed the check before either had
    # written meta.json (see todo.md, 2026-09-11). Both threads start the
    # request at (as close to) the same instant via an Event, and fetch_url
    # sleeps briefly so a request that got past the dedup check stays mid-
    # request long enough for the other thread's request to actually
    # overlap it. With the per-URL lock in place, the second thread blocks
    # until the first finishes, then finds it via find_duplicate_source and
    # never calls fetch_url at all — so exactly one directory and one
    # fetch_url call should result, no matter which thread runs first.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    start = threading.Event()
    fetch_calls = {"n": 0}

    def _fetch(url):
        fetch_calls["n"] += 1
        time.sleep(0.2)
        return "<html><head><title>Fetched Title</title></head><body>hi</body></html>"

    _patch_fetch(monkeypatch, _fetch)
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Extracted body")

    results = [None, None]

    def _post(index):
        start.wait()
        results[index] = client.post("/sources", json={"url": "https://example.com/racy-article"}).json()

    threads = [threading.Thread(target=_post, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    start.set()
    for t in threads:
        t.join(timeout=10)

    assert all(results)
    assert results[0]["id"] == results[1]["id"]
    assert sum(1 for r in results if r.get("duplicate")) == 1
    assert fetch_calls["n"] == 1
    # The real assertion: exactly one source directory was ever created.
    assert len(list((tmp_path / "library").iterdir())) == 1


def test_get_missing_source_returns_404(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    response = client.get("/sources/does-not-exist")
    assert response.status_code == 404


def test_delete_source_removes_it(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    created = client.post("/sources", json={"title": "To Delete", "content": "Body"}).json()

    delete_response = client.delete(f"/sources/{created['id']}")
    assert delete_response.status_code == 204

    get_response = client.get(f"/sources/{created['id']}")
    assert get_response.status_code == 404


def test_delete_missing_source_returns_404(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    response = client.delete("/sources/does-not-exist")
    assert response.status_code == 404


def test_delete_source_cleans_up_graph_provenance(tmp_path: Path, monkeypatch):
    # Regression test: deleting a source used to leave concept_sources/
    # concept_highlights rows pointing at the now-gone source_id, which made
    # a wiki page's "Sources" citation fall back to a bare hex id with no
    # label (found live, 2026-09-10). Deleting the source must clean up both
    # provenance tables too.
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    created = client.post("/sources", json={"title": "To Delete", "content": "Body"}).json()
    source_id = created["id"]

    db_path = graph_db_path(tmp_path)
    init_db(db_path)
    insert_concept(db_path, "c_1", "Term", "def", [0.1], False, "2026-09-10T00:00:00Z")
    link_concept_source(db_path, "c_1", source_id)
    link_concept_highlight(db_path, "c_1", source_id, "h_1")

    delete_response = client.delete(f"/sources/{source_id}")
    assert delete_response.status_code == 204

    assert get_concept_provenance(db_path, "c_1") == []


def test_create_source_from_url_success(tmp_path: Path, monkeypatch, background_analysis_calls):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _patch_fetch(monkeypatch, lambda url: "<html><head><title>Fetched Title</title></head><body>hi</body></html>",
    )
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Extracted body")

    response = client.post("/sources", json={"url": "https://example.com/article"})

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Fetched Title"
    assert body["content"].strip() == "Extracted body"
    assert background_analysis_calls == [body["id"]]


def test_create_source_from_url_login_required_returns_400(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    response = client.post("/sources", json={"url": "https://x.com/someone/status/1"})

    assert response.status_code == 400
    assert response.json()["error_type"] == "login_required"


def test_create_source_from_url_extraction_provider_timeout_returns_504(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _patch_fetch(monkeypatch, lambda url: "<html><head><title>T</title></head><body>hi</body></html>",
    )

    def _raise_timeout(html, url, data_root):
        raise ProviderTimeoutError("provider timed out")

    monkeypatch.setattr("app.routers.sources.extract_content", _raise_timeout)

    response = client.post("/sources", json={"url": "https://example.com/slow"})

    assert response.status_code == 504
    assert response.json()["error_type"] == "timeout"


def test_create_source_from_url_extraction_no_content_returns_422(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _patch_fetch(monkeypatch, lambda url: "<html><head><title>T</title></head><body>nav only</body></html>",
    )

    def _raise_no_content(html, url, data_root):
        raise ExtractionFailedError("no article content found")

    monkeypatch.setattr("app.routers.sources.extract_content", _raise_no_content)

    response = client.post("/sources", json={"url": "https://example.com/spa-shell"})

    assert response.status_code == 422
    assert response.json()["error_type"] == "no_content"
    # A rejected extraction must not leave a source directory behind — otherwise a retry after
    # fixing the underlying capture is blocked by find_duplicate_source matching this garbage.
    assert not (tmp_path / "library").exists() or not any((tmp_path / "library").iterdir())


def test_create_source_missing_title_or_content_without_url_returns_400(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    response = client.post("/sources", json={"title": "Only Title"})

    assert response.status_code == 400


def test_create_source_from_url_extraction_config_error_returns_400(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _patch_fetch(monkeypatch, lambda url: "<html><head><title>T</title></head><body>hi</body></html>",
    )

    def _raise_config_error(html, url, data_root):
        raise ConfigError("bad config")

    monkeypatch.setattr("app.routers.sources.extract_content", _raise_config_error)

    response = client.post("/sources", json={"url": "https://example.com/bad-config"})

    assert response.status_code == 400
    assert response.json()["error_type"] == "config"


def test_mark_source_read(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    created = client.post("/sources", json={"title": "T", "content": "c"}).json()
    assert created["read_at"] is None

    response = client.post(f"/sources/{created['id']}/read")
    assert response.status_code == 200
    assert response.json()["read_at"]

    # Idempotent: a second call returns the same read_at.
    second = client.post(f"/sources/{created['id']}/read")
    assert second.json()["read_at"] == response.json()["read_at"]

    # Reflected back in list/get.
    listed = client.get("/sources").json()
    assert listed[0]["read_at"] == response.json()["read_at"]
    fetched = client.get(f"/sources/{created['id']}").json()
    assert fetched["read_at"] == response.json()["read_at"]


def test_mark_missing_source_read_returns_404(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    response = client.post("/sources/does-not-exist/read")
    assert response.status_code == 404


def test_create_source_with_prefetched_html_skips_fetch_url(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    def _unexpected_fetch(url):
        raise AssertionError("fetch_url should not be called when html is supplied")

    _patch_fetch(monkeypatch, _unexpected_fetch)
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Extracted body")

    response = client.post(
        "/sources",
        json={
            "url": "https://example.com/member-article",
            "title": "Ignored — extension-supplied title is not used for meta.original_title",
            "html": "<html><head><title>Captured Title</title></head><body>member content</body></html>",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Captured Title"
    assert body["content"].strip() == "Extracted body"


def test_preview_triage_returns_duplicate_without_calling_extract_content(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _patch_fetch(monkeypatch, lambda url: "<html><head><title>Fetched Title</title></head><body>hi</body></html>",
    )
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Extracted body")
    saved = client.post("/sources", json={"url": "https://example.com/article"}).json()

    def _fail_if_called(*args, **kwargs):
        raise AssertionError("extract_content should not be called for a duplicate URL")

    monkeypatch.setattr("app.routers.sources.extract_content", _fail_if_called)

    response = client.post(
        "/sources/preview-triage",
        json={"url": "https://example.com/article", "html": "<html>irrelevant</html>"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["duplicate"] is True
    assert body["id"] == saved["id"]
    assert body["triage"] is None
    # No new library entries were created by the preview call.
    assert len(list((tmp_path / "library").iterdir())) == 1


def test_preview_triage_success_writes_nothing_to_disk(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    (tmp_path / "config.json").write_text('{"strategy": "api-key", "provider": "anthropic", "api_key": "fake"}')
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Extracted body")
    monkeypatch.setattr(
        "app.routers.sources.run_triage",
        lambda state: {
            "triage": {
                "score": 72,
                "action": "worth_reading",
                "reason": "Clear and specific.",
                "read_time_minutes": 4,
                "density": 70,
                "originality": 65,
            },
            "triage_error": None,
        },
    )

    # The endpoint's actual promise is that NOTHING under data_root changes —
    # not just library/ — so snapshot the full recursive listing before and
    # after rather than checking one subdirectory. tmp_path may have no files
    # yet at all (only config.json written above), which this handles fine.
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))

    response = client.post(
        "/sources/preview-triage",
        json={"url": "https://example.com/new-article", "html": "<html><body>Some content</body></html>"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["duplicate"] is False
    assert body["triage"]["score"] == 72
    assert body["triage"]["action"] == "worth_reading"

    after = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    assert before == after


def test_preview_triage_extraction_provider_timeout_returns_504(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    (tmp_path / "config.json").write_text('{"strategy": "api-key", "provider": "anthropic", "api_key": "fake"}')

    def _raise_timeout(html, url, data_root):
        raise ProviderTimeoutError("provider timed out")

    monkeypatch.setattr("app.routers.sources.extract_content", _raise_timeout)

    response = client.post(
        "/sources/preview-triage",
        json={"url": "https://example.com/slow", "html": "<html><body>hi</body></html>"},
    )

    assert response.status_code == 504
    assert response.json()["error_type"] == "timeout"


def test_preview_triage_extraction_no_content_returns_422(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    (tmp_path / "config.json").write_text('{"strategy": "api-key", "provider": "anthropic", "api_key": "fake"}')

    def _raise_no_content(html, url, data_root):
        raise ExtractionFailedError("no article content found")

    monkeypatch.setattr("app.routers.sources.extract_content", _raise_no_content)

    response = client.post(
        "/sources/preview-triage",
        json={"url": "https://example.com/spa-shell", "html": "<html><body>nav only</body></html>"},
    )

    assert response.status_code == 422
    assert response.json()["error_type"] == "no_content"


def test_preview_triage_triage_failure_returns_502(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    (tmp_path / "config.json").write_text('{"strategy": "api-key", "provider": "anthropic", "api_key": "fake"}')
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Extracted body")
    monkeypatch.setattr(
        "app.routers.sources.run_triage",
        lambda state: {"triage": None, "triage_error": "model returned invalid JSON"},
    )

    response = client.post(
        "/sources/preview-triage",
        json={"url": "https://example.com/bad-response", "html": "<html><body>hi</body></html>"},
    )

    assert response.status_code == 502
    assert response.json()["error_type"] == "error"


def test_preview_triage_missing_url_or_html_returns_400(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    response = client.post("/sources/preview-triage", json={"title": "No url or html"})

    assert response.status_code == 400
    body = response.json()
    assert body["error_type"] == "invalid"


def test_preview_triage_exercises_real_run_triage_against_a_fake_provider(tmp_path: Path, monkeypatch):
    """Every other preview-triage test monkeypatches run_triage itself, so the
    contract between the endpoint's hand-built AnalysisState dict and what
    run_triage actually reads from it (title/content/config/data_root) is
    never exercised. Here we patch one level lower — build_provider inside
    app.analysis.nodes — and let the real run_triage parse/validate a canned
    provider response via Triage.model_validate."""
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    (tmp_path / "config.json").write_text('{"strategy": "api-key", "provider": "anthropic", "api_key": "fake"}')
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Some plain content")

    class _FakeProvider:
        def complete(self, prompt):
            return (
                '{"score": 55, "action": "skim", "reason": "test", '
                '"read_time_minutes": 3, "density": 50, "originality": 50}'
            )

    monkeypatch.setattr("app.analysis.nodes.build_provider", lambda config, data_root: _FakeProvider())

    response = client.post(
        "/sources/preview-triage",
        json={"url": "https://example.com/real-triage", "html": "<html><body>content</body></html>"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["duplicate"] is False
    assert body["triage"]["score"] == 55
    assert body["triage"]["action"] == "skim"


def test_get_source_preview_returns_digest_summary_for_html_source(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    create_response = client.post("/sources", json={"title": "An Article", "content": "body text"})
    source_id = create_response.json()["id"]
    # Force type=html directly in meta.json (plain-text creation defaults to "text";
    # this test only needs a source whose type is html, not a real URL fetch).
    meta_path = tmp_path / "library" / source_id / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["type"] = "html"
    meta_path.write_text(json.dumps(meta))
    analysis_path = tmp_path / "library" / source_id / "analysis.json"
    analysis_path.write_text(json.dumps({
        "triage": None, "triage_error": None,
        "digest": {"summary": "A short summary.", "highlights": [], "concepts": [], "structure": []},
        "digest_error": None, "critique": None, "critique_error": None,
        "claims": None, "claims_error": None, "connections": [], "analyzed_at": "2026-09-10T00:00:00Z",
    }))

    response = client.get(f"/sources/{source_id}/preview")

    assert response.status_code == 200
    body = response.json()
    assert body["type"] == "html"
    assert body["preview_text"] == "A short summary."


def test_get_source_preview_returns_fallback_for_unanalyzed_html_source(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    create_response = client.post("/sources", json={"title": "An Article", "content": "body text"})
    source_id = create_response.json()["id"]
    meta_path = tmp_path / "library" / source_id / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["type"] = "html"
    meta_path.write_text(json.dumps(meta))

    response = client.get(f"/sources/{source_id}/preview")

    assert response.status_code == 200
    assert response.json()["preview_text"] == "Not analyzed yet."


def test_get_source_preview_returns_raw_content_for_text_source(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    create_response = client.post("/sources", json={"title": "My Note", "content": "note body"})
    source_id = create_response.json()["id"]

    response = client.get(f"/sources/{source_id}/preview")

    assert response.status_code == 200
    body = response.json()
    assert body["type"] == "text"
    assert body["preview_text"] == "note body"


def test_get_source_preview_404s_for_missing_source(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))

    response = client.get("/sources/does-not-exist/preview")

    assert response.status_code == 404


def test_create_source_from_url_stores_tidied_content(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _patch_fetch(monkeypatch, lambda url: "<html><title>T</title></html>")
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Loading slides…\n\nBody")
    monkeypatch.setattr("app.routers.sources.tidy_content", lambda content, title, data_root: "Body")

    created = client.post("/sources", json={"url": "https://example.com/tidy"}).json()

    assert client.get(f"/sources/{created['id']}").json()["content"].strip() == "Body"


def _page(canonical: str, body: str = "hi") -> str:
    return f'<html><head><title>T</title><link rel="canonical" href="{canonical}"></head><body>{body}</body></html>'


def test_create_source_from_another_link_to_a_saved_article_returns_it_without_extracting(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    _patch_fetch(monkeypatch, lambda url: _page("https://medium.com/pub/the-article-2fed163852e9"))
    extracted = []
    monkeypatch.setattr(
        "app.routers.sources.extract_content", lambda html, url, data_root: extracted.append(url) or "Body"
    )

    first = client.post("/sources", json={"url": "https://medium.com/p/2fed163852e9?source=email-a"}).json()
    second = client.post("/sources", json={"url": "https://medium.com/@someone/the-article-2fed163852e9?source=b"}).json()

    assert second["duplicate"] is True
    assert second["id"] == first["id"]
    assert extracted == ["https://medium.com/p/2fed163852e9?source=email-a"]
    assert len(list((tmp_path / "library").iterdir())) == 1


PAYWALLED = (
    '<script type="application/ld+json">{"isAccessibleForFree":false}</script>'
    '<script>window.__APOLLO_STATE__ = {"Post:1":{"wordCount":3000}}</script>'
)


def test_paywall_preview_is_flagged_and_does_not_block_capturing_the_full_article(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    url = "https://medium.com/p/2fed163852e9"
    _patch_fetch(monkeypatch, lambda u: _page("https://medium.com/pub/a-2fed163852e9", PAYWALLED))
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, u, data_root: "Only the opening…")
    preview = client.post("/sources", json={"url": url}).json()

    assert client.get(f"/sources/{preview['id']}").json()["preview_only"] is True
    assert [s["preview_only"] for s in client.get("/sources").json()] == [True]

    # Re-adding the same link (say, once a login cookie is configured) fetches again rather than
    # answering with the preview.
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, u, data_root: "word " * 2900)
    full = client.post("/sources", json={"url": url}).json()

    assert full.get("duplicate") is not True
    assert full["id"] != preview["id"]
    assert client.get(f"/sources/{full['id']}").json()["preview_only"] is False


def test_articles_redirected_to_one_wall_on_another_host_are_not_duplicates_of_each_other(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("ASTERISM_DATA_ROOT", str(tmp_path))
    wall = '<html><head><title>Sign in</title><link rel="canonical" href="https://consent.example.com/"></head></html>'
    monkeypatch.setattr(
        "app.routers.sources.fetch_page", lambda url, site_cookies=None: (wall, "https://consent.example.com/")
    )
    monkeypatch.setattr("app.routers.sources.extract_content", lambda html, url, data_root: "Body")

    first = client.post("/sources", json={"url": "https://example.com/a/first"}).json()
    second = client.post("/sources", json={"url": "https://example.com/a/second"}).json()

    assert second.get("duplicate") is not True
    assert second["id"] != first["id"]
