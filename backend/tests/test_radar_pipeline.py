from pathlib import Path

from app.providers.base import Provider, ProviderMissingError
from app.radar.fetcher import FeedFetchError
from app.radar.pipeline import refresh_radar
from app.radar_store.store import (
    delete_feed_source,
    init_db,
    insert_feed_source,
    list_feed_sources,
    list_new_radar_items,
    radar_db_path,
    update_feed_source_fetch_status,
)


class _StubProvider(Provider):
    def complete(self, prompt: str) -> str:
        return '{"relevance_score": 0.8, "quality_score": 0.7, "reasoning": "Relevant and substantive."}'


def _setup(tmp_path: Path):
    db_path = radar_db_path(tmp_path)
    init_db(db_path)
    # init_db seeds DEFAULT_FEED_SOURCES on first run; clear them so these
    # tests only see the sources they explicitly insert.
    for source in list_feed_sources(db_path):
        delete_feed_source(db_path, source["id"])
    return db_path


def test_refresh_radar_happy_path(tmp_path: Path, monkeypatch):
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Good Source", "https://good.example.com/rss", "2026-08-02T00:00:00+00:00")

    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": "https://good.example.com/post", "title": "A Post", "summary": "About agents.", "published_at": None}],
    )
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr(
        "app.radar.pipeline.coarse_filter",
        lambda graph_db_path, api_key, items, boost_terms, top_n=20, return_rejected=False, **_kwargs: (
            [{**i, "_coarse_score": 0.9} for i in items], []
        ),
    )
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: ("<html>full article body</html>", url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "full article body")
    monkeypatch.setattr(
        "app.radar.pipeline.judge_item",
        lambda provider, text, source_name, terms: {"relevance_score": 0.8, "quality_score": 0.7, "reasoning": "Relevant and substantive."},
    )

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert summary["Good Source"]["fetched"] == 1
    assert summary["Good Source"]["new"] == 1
    assert summary["Good Source"]["error"] is None

    items = list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00")
    assert len(items) == 1
    assert items[0]["relevance_score"] == 0.8


def test_refresh_radar_one_bad_source_does_not_block_others(tmp_path: Path, monkeypatch):
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "bad", "Bad Source", "https://bad.example.com/rss", "2026-08-02T00:00:00+00:00")
    insert_feed_source(db_path, "good", "Good Source", "https://good.example.com/rss", "2026-08-02T00:00:00+00:00")

    def _fetch(url):
        if "bad" in url:
            raise FeedFetchError("feed is broken")
        return []

    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", _fetch)
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr("app.radar.pipeline.coarse_filter", lambda *a, **k: ([], []))

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert summary["Bad Source"]["error"] is not None
    assert summary["Good Source"]["error"] is None


def test_refresh_radar_disabled_source_is_skipped(tmp_path: Path, monkeypatch):
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Disabled Source", "https://disabled.example.com/rss", "2026-08-02T00:00:00+00:00")
    from app.radar_store.store import update_feed_source

    update_feed_source(db_path, "s1", enabled=False)

    fetch_called = []
    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", lambda url: fetch_called.append(url) or [])

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert fetch_called == []
    assert "Disabled Source" not in summary


def test_refresh_radar_coarse_filter_runtime_error_does_not_abort_run(tmp_path: Path, monkeypatch):
    """coarse_filter now runs exactly once per run over the combined
    candidate pool from every source (not once per source), so a failure
    inside it (embed_text raising ProviderConfigError/ProviderError, or
    nearest_neighbors raising e.g. sqlite3.OperationalError on a locked
    graph.db) is a run-level event, not attributable to one source. It must
    not abort the whole run, and must not wipe out the per-source
    fetch-status bookkeeping already recorded in pass 1."""
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Source One", "https://one.example.com/rss", "2026-08-02T00:00:00+00:00")
    insert_feed_source(db_path, "s2", "Source Two", "https://two.example.com/rss", "2026-08-02T00:00:00+00:00")

    def _fetch(url):
        return [{"url": f"{url}/post", "title": "A Post", "summary": "About agents.", "published_at": None}]

    def _coarse_filter(graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs):
        raise RuntimeError("graph.db is locked")

    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", _fetch)
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr("app.radar.pipeline.coarse_filter", _coarse_filter)

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert summary["Source One"]["error"] is None
    assert summary["Source Two"]["error"] is None
    assert summary["Source One"]["new"] == 0
    assert summary["Source Two"]["new"] == 0


def test_refresh_radar_calls_coarse_filter_once_per_run_not_per_source(tmp_path: Path, monkeypatch):
    """coarse_filter's top_n (default 20) is meant to cap candidates per RUN,
    not per source — calling it once per source would let up to top_n *
    num_sources items through to the expensive full-content-fetch + judge
    step. Assert it's called exactly once regardless of source count."""
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Source One", "https://one.example.com/rss", "2026-08-02T00:00:00+00:00")
    insert_feed_source(db_path, "s2", "Source Two", "https://two.example.com/rss", "2026-08-02T00:00:00+00:00")

    def _fetch(url):
        return [{"url": f"{url}/post", "title": "A Post", "summary": "About agents.", "published_at": None}]

    call_count = {"n": 0}

    def _coarse_filter(graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs):
        call_count["n"] += 1
        return [{**i, "_coarse_score": 0.9} for i in items], []

    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", _fetch)
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr("app.radar.pipeline.coarse_filter", _coarse_filter)
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: ("<html>full article body</html>", url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "full article body")
    monkeypatch.setattr(
        "app.radar.pipeline.judge_item",
        lambda provider, text, source_name, terms: {"relevance_score": 0.8, "quality_score": 0.7, "reasoning": "ok"},
    )

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert call_count["n"] == 1


def test_refresh_radar_skips_items_below_relevance_floor(tmp_path: Path, monkeypatch):
    """A coarse-filtered candidate that judges as low-relevance (e.g. on a
    fresh install with an empty concept graph, where every coarse score is
    0.0) must not be persisted — that's noise, not a recommendation."""
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Source One", "https://one.example.com/rss", "2026-08-02T00:00:00+00:00")

    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": "https://one.example.com/post", "title": "A Post", "summary": "About agents.", "published_at": None}],
    )
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr(
        "app.radar.pipeline.coarse_filter",
        lambda graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs: ([{**i, "_coarse_score": 0.0} for i in items], []),
    )
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: ("<html>full article body</html>", url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "full article body")
    monkeypatch.setattr(
        "app.radar.pipeline.judge_item",
        lambda provider, text, source_name, terms: {"relevance_score": 0.05, "quality_score": 0.7, "reasoning": "Not really relevant."},
    )

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert summary["Source One"]["new"] == 0
    assert list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00") == []


def test_refresh_radar_persists_below_floor_items_as_rejected(tmp_path: Path, monkeypatch):
    """A below-floor item must still be written to radar_items (status='rejected')
    so it's excluded from cross-run dedup re-fetching, instead of being silently
    dropped and re-judged by the LLM on every future refresh."""
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Source One", "https://one.example.com/rss", "2026-08-02T00:00:00+00:00")

    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": "https://one.example.com/post", "title": "A Post", "summary": "About agents.", "published_at": None}],
    )
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr(
        "app.radar.pipeline.coarse_filter",
        lambda graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs: ([{**i, "_coarse_score": 0.0} for i in items], []),
    )
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: ("<html>full article body</html>", url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "full article body")
    monkeypatch.setattr(
        "app.radar.pipeline.judge_item",
        lambda provider, text, source_name, terms: {"relevance_score": 0.05, "quality_score": 0.7, "reasoning": "Not really relevant."},
    )

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    from app.radar_store.store import list_all_radar_item_urls

    # Still excluded from GET /radar (list_new_radar_items filters status='new')...
    assert list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00") == []
    # ...but present for cross-run dedup, so it's never re-judged again.
    assert "https://one.example.com/post" in list_all_radar_item_urls(db_path)


def test_refresh_radar_persists_per_item_judge_failures_as_rejected(tmp_path: Path, monkeypatch):
    """A per-item content-fetch/judgment failure (e.g. a host that blocks
    automated requests, confirmed live against openai.com) on an item with
    no excerpt to fall back on must still be
    written to radar_items (status='rejected') so it enters the cross-run
    dedup set — otherwise the same permanently-failing URL is re-fetched,
    re-embedded, and re-blocked on every future refresh forever."""
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Blocking Source", "https://blocking.example.com/rss", "2026-08-02T00:00:00+00:00")

    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": "https://blocking.example.com/post", "title": "A Post", "summary": "", "published_at": None}],
    )
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr(
        "app.radar.pipeline.coarse_filter",
        lambda graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs: ([{**i, "_coarse_score": 0.42} for i in items], []),
    )

    def _fetch_url(url, site_cookies=None):
        raise RuntimeError("This site blocks automated requests.")

    monkeypatch.setattr("app.radar.pipeline.fetch_page", _fetch_url)

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert summary["Blocking Source"]["new"] == 0

    from app.radar_store.store import list_all_radar_item_urls

    # Present for cross-run dedup, so it's never retried again...
    assert "https://blocking.example.com/post" in list_all_radar_item_urls(db_path)
    # ...but excluded from GET /radar (status != 'new').
    assert list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00") == []


def test_refresh_radar_judge_provider_missing_error_isolated_to_source(tmp_path: Path, monkeypatch):
    """judge_item raising ProviderMissingError/ProviderConfigError signals a
    systemic provider misconfiguration, not a per-item content failure — it
    must propagate to source-level error handling (not be silently caught by
    the per-item except-and-skip), and must still not abort the whole run."""
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Misconfigured Source", "https://misconfigured.example.com/rss", "2026-08-02T00:00:00+00:00")
    insert_feed_source(db_path, "s2", "Good Source", "https://good.example.com/rss", "2026-08-02T00:00:00+00:00")

    def _fetch(url):
        return [{"url": f"{url}/post", "title": "A Post", "summary": "About agents.", "published_at": None}]

    def _judge_item(provider, text, source_name, terms):
        if source_name == "Misconfigured Source":
            raise ProviderMissingError("chat provider is not configured")
        return {"relevance_score": 0.8, "quality_score": 0.7, "reasoning": "ok"}

    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", _fetch)
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr(
        "app.radar.pipeline.coarse_filter",
        lambda graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs: ([{**i, "_coarse_score": 0.9} for i in items], []),
    )
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: ("<html>full article body</html>", url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "full article body")
    monkeypatch.setattr("app.radar.pipeline.judge_item", _judge_item)

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert summary["Misconfigured Source"]["error"] is not None
    assert summary["Misconfigured Source"]["new"] == 0
    assert summary["Good Source"]["error"] is None
    assert summary["Good Source"]["new"] == 1


def _excerpt_setup(tmp_path: Path, monkeypatch, judged: list):
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Paywalled Source", "https://paper.example.com/rss", "2026-08-02T00:00:00+00:00")
    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": "https://paper.example.com/story", "title": "A Story", "summary": "A long excerpt about agent memory architectures.", "published_at": None}],
    )
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr(
        "app.radar.pipeline.coarse_filter",
        lambda graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs: ([{**i, "_coarse_score": 0.9} for i in items], []),
    )

    def _judge(provider, text, source_name, terms):
        judged.append(text)
        return {"relevance_score": 0.8, "quality_score": 0.6, "reasoning": "On topic."}

    monkeypatch.setattr("app.radar.pipeline.judge_item", _judge)
    return db_path


def test_refresh_radar_judges_excerpt_when_article_fetch_fails(tmp_path: Path, monkeypatch):
    judged = []
    db_path = _excerpt_setup(tmp_path, monkeypatch, judged)

    def _fetch_url(url, site_cookies=None):
        raise RuntimeError("403 Forbidden")

    monkeypatch.setattr("app.radar.pipeline.fetch_page", _fetch_url)

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert summary["Paywalled Source"]["new"] == 1
    assert judged == ["A Story\n\nA long excerpt about agent memory architectures."]
    [item] = list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00")
    assert item["reasoning"].endswith("likely a paywall.)")


def test_refresh_radar_judges_excerpt_when_page_is_a_teaser(tmp_path: Path, monkeypatch):
    judged = []
    _excerpt_setup(tmp_path, monkeypatch, judged)
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: ("<html>Subscribe</html>", url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "Subscribe to read.")

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert judged == ["A Story\n\nA long excerpt about agent memory architectures."]


def test_refresh_radar_judges_full_text_when_page_opens(tmp_path: Path, monkeypatch):
    judged = []
    db_path = _excerpt_setup(tmp_path, monkeypatch, judged)
    full = "Full article body. " * 20
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: ("<html>...</html>", url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: full)

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert judged == [full]
    [item] = list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00")
    assert item["reasoning"] == "On topic."


def test_refresh_radar_reads_gmail_sources_with_newsletter_fetcher(tmp_path: Path, monkeypatch):
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "g1", "Newsletters", "gmail:Newsletters", "2026-08-02T00:00:00+00:00")
    seen = {}

    def _newsletters(source, data_root, provider):
        seen["url"] = source["url"]
        return [{"url": "https://news.example.com/a", "title": "A", "summary": "via Brief: blurb", "published_at": None}]

    def _rss(url):
        raise AssertionError("gmail: sources must not go through the RSS fetcher")

    monkeypatch.setattr("app.radar.pipeline.fetch_newsletter_items", _newsletters)
    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", _rss)
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr(
        "app.radar.pipeline.coarse_filter",
        lambda graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs: ([], [{**i, "_coarse_score": 0.1} for i in items]),
    )

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert seen["url"] == "gmail:Newsletters"
    assert summary["Newsletters"] == {"fetched": 1, "new": 0, "error": None}


def _last_fetched_at(db_path: Path, source_id: str):
    return next(s for s in list_feed_sources(db_path) if s["id"] == source_id)["last_fetched_at"]


def test_refresh_radar_failed_fetch_keeps_last_fetched_at(tmp_path: Path, monkeypatch):
    # The Gmail source reads mail since last_fetched_at, so a failed fetch
    # advancing it would silently skip the mail that arrived meanwhile.
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Src", "https://a.example.com/rss", "2026-08-02T00:00:00+00:00")
    update_feed_source_fetch_status(db_path, "s1", status="ok", error=None, fetched_at="2026-12-01T08:00:00+00:00")

    def _fetch(url):
        raise FeedFetchError("bad login")

    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", _fetch)
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    source = next(s for s in list_feed_sources(db_path) if s["id"] == "s1")
    assert source["last_fetch_status"] == "error"
    assert source["last_fetched_at"] == "2026-12-01T08:00:00+00:00"


def test_refresh_radar_coarse_filter_failure_keeps_last_fetched_at(tmp_path: Path, monkeypatch):
    # Fetched items never reach ranking when the coarse filter fails (e.g. a
    # bad embeddings key), so the next run has to fetch them again.
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Src", "https://a.example.com/rss", "2026-08-02T00:00:00+00:00")
    update_feed_source_fetch_status(db_path, "s1", status="ok", error=None, fetched_at="2026-12-01T08:00:00+00:00")

    def _coarse_filter(*a, **k):
        raise RuntimeError("401 invalid api key")

    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": "https://a.example.com/p", "title": "P", "summary": "", "published_at": None}],
    )
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr("app.radar.pipeline.coarse_filter", _coarse_filter)
    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert _last_fetched_at(db_path, "s1") == "2026-12-01T08:00:00+00:00"


def test_refresh_radar_advances_last_fetched_at_once_items_reach_ranking(tmp_path: Path, monkeypatch):
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Src", "https://a.example.com/rss", "2026-08-02T00:00:00+00:00")
    update_feed_source_fetch_status(db_path, "s1", status="ok", error=None, fetched_at="2026-12-01T08:00:00+00:00")

    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", lambda url: [])
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())
    monkeypatch.setattr("app.radar.pipeline.coarse_filter", lambda *a, **k: ([], []))
    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert _last_fetched_at(db_path, "s1") > "2026-12-01T08:00:00+00:00"


def _two_newsletters_one_article(tmp_path: Path, monkeypatch, judged: list, coarse_inputs: list):
    """The case that prompted canonical dedup: two newsletters link one Medium
    post under different URLs (a full slug link and a /p/<id> short link, each
    with its own tracking query)."""
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "g1", "Digest", "https://digest.example.com/rss", "2026-08-02T00:00:00+00:00")
    insert_feed_source(db_path, "g2", "Author", "https://author.example.com/rss", "2026-08-02T00:00:00+00:00")
    links = {
        "https://digest.example.com/rss": "https://medium.com/@yi/a-post-2fed?source=digest",
        "https://author.example.com/rss": "https://medium.com/p/2fed?source=profile",
    }
    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": links[url], "title": "A Post", "summary": "About agents.", "published_at": None}],
    )
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: set())

    def _coarse_filter(graph_db_path, api_key, items, boost_terms, top_n=20, **_kwargs):
        coarse_inputs.extend(items)
        return [{**i, "_coarse_score": 0.9} for i in items], []

    monkeypatch.setattr("app.radar.pipeline.coarse_filter", _coarse_filter)
    page = '<html><head><link rel="canonical" href="https://medium.com/@yi/a-post-2fed"></head></html>'
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: (page, url))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "full article body")

    def _judge_item(provider, text, source_name, terms):
        judged.append(source_name)
        return {"relevance_score": 0.9, "quality_score": 0.5, "reasoning": "On topic."}

    monkeypatch.setattr("app.radar.pipeline.judge_item", _judge_item)
    return db_path


def test_refresh_radar_judges_one_article_once_across_different_links(tmp_path: Path, monkeypatch):
    from app.radar_store.store import list_all_radar_item_urls

    judged, coarse_inputs = [], []
    db_path = _two_newsletters_one_article(tmp_path, monkeypatch, judged, coarse_inputs)

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert judged == ["Digest"]
    assert summary["Author"]["new"] == 0
    [item] = list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00")
    assert item["url"] == "https://medium.com/@yi/a-post-2fed?source=digest"
    # Both links and the canonical URL are remembered, so neither is fetched again.
    assert list_all_radar_item_urls(db_path) == {
        "https://medium.com/@yi/a-post-2fed?source=digest",
        "https://medium.com/p/2fed?source=profile",
        "https://medium.com/@yi/a-post-2fed",
    }


def test_refresh_radar_skips_an_article_already_in_the_library_under_another_link(tmp_path: Path, monkeypatch):
    judged, coarse_inputs = [], []
    db_path = _two_newsletters_one_article(tmp_path, monkeypatch, judged, coarse_inputs)
    monkeypatch.setattr("app.radar.pipeline.list_source_urls", lambda data_root: {"https://medium.com/@yi/a-post-2fed"})

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert judged == []
    assert list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00") == []


def test_refresh_radar_embeds_a_link_two_sources_share_only_once(tmp_path: Path, monkeypatch):
    judged, coarse_inputs = [], []
    _two_newsletters_one_article(tmp_path, monkeypatch, judged, coarse_inputs)
    monkeypatch.setattr(
        "app.radar.pipeline.fetch_feed_items",
        lambda url: [{"url": "https://example.com/same", "title": "Same", "summary": "", "published_at": None}],
    )

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert [i["url"] for i in coarse_inputs] == ["https://example.com/same"]
    assert len(judged) == 1


def test_refresh_radar_does_not_dedupe_two_articles_behind_the_same_wall(tmp_path: Path, monkeypatch):
    judged, coarse_inputs = [], []
    db_path = _two_newsletters_one_article(tmp_path, monkeypatch, judged, coarse_inputs)
    wall = '<html><head><link rel="canonical" href="https://consent.example.com/consent"></head></html>'
    monkeypatch.setattr("app.radar.pipeline.fetch_page", lambda url, site_cookies=None: (wall, "https://consent.example.com/consent"))
    monkeypatch.setattr("app.radar.pipeline.extract_content", lambda html, url, data_root: "Accept")

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert sorted(judged) == ["Author", "Digest"]
    assert len(list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00")) == 2


def test_refresh_radar_a_failed_judgment_leaves_the_other_link_free(tmp_path: Path, monkeypatch):
    judged, coarse_inputs = [], []
    db_path = _two_newsletters_one_article(tmp_path, monkeypatch, judged, coarse_inputs)

    def _judge_item(provider, text, source_name, terms):
        judged.append(source_name)
        if len(judged) == 1:
            raise RuntimeError("model returned garbage")
        return {"relevance_score": 0.9, "quality_score": 0.5, "reasoning": "On topic."}

    monkeypatch.setattr("app.radar.pipeline.judge_item", _judge_item)

    refresh_radar(tmp_path, _StubProvider(), "fake-embed-key")

    assert judged == ["Digest", "Author"]
    [item] = list_new_radar_items(db_path, cutoff_iso="2020-01-01T00:00:00+00:00")
    assert item["url"] == "https://medium.com/p/2fed?source=profile"


def test_refresh_radar_source_ids_limits_the_run(tmp_path: Path, monkeypatch):
    db_path = _setup(tmp_path)
    insert_feed_source(db_path, "s1", "Retry Me", "https://retry.example.com/rss", "2026-08-02T00:00:00+00:00")
    insert_feed_source(db_path, "s2", "Done Today", "https://done.example.com/rss", "2026-08-02T00:00:00+00:00")
    fetched = []
    monkeypatch.setattr("app.radar.pipeline.fetch_feed_items", lambda url: fetched.append(url) or [])

    summary = refresh_radar(tmp_path, _StubProvider(), "fake-embed-key", source_ids={"s1"})

    assert fetched == ["https://retry.example.com/rss"]
    assert list(summary) == ["Retry Me"]
