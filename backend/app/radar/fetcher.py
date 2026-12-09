"""RSS/Atom feed fetching for Radar. Fetches the feed's raw XML through the
existing SSRF-guarded app.ingestion.fetcher.fetch_url (same guard used for
every other outbound fetch in this codebase — no new fetch path), then
parses it with feedparser. See
docs/superpowers/specs/2026-08-02-radar-content-discovery-design.md.
"""

import io
from datetime import datetime, timezone

import feedparser
from lxml import html as lxml_html

from app.ingestion.fetcher import FetchError, fetch_url


class FeedFetchError(Exception):
    pass


def plain_text(html: str) -> str:
    """Feed summaries are usually HTML, but Radar shows them as text and the
    library stores markdown, where raw tags would render literally."""
    if not html.strip():
        return ""
    return " ".join(lxml_html.fromstring(html).text_content().split())


def fetch_feed_items(url: str) -> list[dict]:
    """Returns a list of {"url", "title", "summary", "published_at"} dicts,
    one per feed entry. Raises FeedFetchError on any fetch failure or on a
    feed that feedparser cannot parse at all (its bozo flag with no usable
    entries) — callers treat this as a per-source failure that must not
    abort the whole refresh run."""
    try:
        raw = fetch_url(url)
    except FetchError as exc:
        raise FeedFetchError(f"Failed to fetch feed {url}: {exc}") from exc

    # feedparser.parse() treats a str argument as a URL-or-filename BEFORE
    # treating it as raw feed data. If `raw`'s body happens to parse as a URL
    # (e.g. a malicious feed server returns a body of exactly
    # "http://169.254.169.254/latest/meta-data/"), feedparser would fetch
    # THAT itself with zero SSRF protection, bypassing the guard fetch_url
    # already applied. Wrapping in BytesIO forces feedparser down its
    # "already have data" code path (the hasattr(..., 'read') branch),
    # skipping both the URL-fetch and local-file-read branches entirely.
    parsed = feedparser.parse(io.BytesIO(raw.encode("utf-8")))
    if parsed.bozo and not parsed.entries:
        raise FeedFetchError(f"Feed at {url} could not be parsed: {parsed.bozo_exception}")

    items = []
    for entry in parsed.entries:
        link = entry.get("link")
        title = entry.get("title")
        if not link or not title:
            continue
        published_at = None
        if entry.get("published_parsed"):
            published_at = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc).isoformat()
        items.append(
            {
                "url": link,
                "title": title,
                "summary": plain_text(entry.get("summary", "")),
                "published_at": published_at,
            }
        )
    return items
