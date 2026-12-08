import json
import threading
from email.message import EmailMessage
from pathlib import Path

import pytest

from app.providers.base import Provider
from app.radar import newsletters
from app.radar.newsletters import (
    NewsletterFetchError,
    _email_to_text,
    _since,
    fetch_newsletter_items,
    is_gmail_source,
    parse_extraction_response,
)

_HTML = """<html><head><style>.x{}</style></head><body>
<h1>Morning Brief</h1>
<p>Researchers show <a href="https://news.example.com/agents">agents that remember</a> across sessions.</p>
<p><a href="https://brief.example.com/unsubscribe?u=1">Unsubscribe</a></p>
</body></html>"""


def _newsletter(html: str = _HTML) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = "Morning Brief <hello@brief.example.com>"
    msg["Date"] = "Tue, 08 Dec 2026 06:00:00 +0000"
    msg["Subject"] = "Today"
    msg.set_content("plain fallback")
    msg.add_alternative(html, subtype="html")
    return msg


class _Provider(Provider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.responses.pop(0)


def _config(tmp_path: Path, gmail=True):
    data = {"strategy": "cli", "provider": "claude"}
    if gmail:
        data["gmail"] = {"address": "me@gmail.com", "app_password": "app-pass"}
    (tmp_path / "config.json").write_text(json.dumps(data))


def test_is_gmail_source():
    assert is_gmail_source("gmail:Newsletters")
    assert not is_gmail_source("https://example.com/rss.xml")


def test_email_to_text_keeps_links_inline_and_drops_styles():
    text = _email_to_text(_newsletter())
    assert "[agents that remember](https://news.example.com/agents)" in text
    assert ".x{}" not in text


def test_parse_extraction_response_never_passes_unsubscribe_or_non_http_links():
    raw = json.dumps(
        {
            "stories": [
                {"title": "Agents", "url": "https://news.example.com/agents", "blurb": "Memory."},
                {"title": "Leave", "url": "https://brief.example.com/Unsubscribe?u=1", "blurb": ""},
                {"title": "Mail", "url": "mailto:hello@brief.example.com", "blurb": ""},
                {"title": "", "url": "https://news.example.com/untitled", "blurb": ""},
            ]
        }
    )
    assert parse_extraction_response(raw) == [
        {"title": "Agents", "url": "https://news.example.com/agents", "blurb": "Memory."}
    ]


def test_fetch_newsletter_items_turns_each_story_into_an_item(tmp_path: Path, monkeypatch):
    _config(tmp_path)
    captured = {}

    def _fetch(address, app_password, label, since):
        captured.update(address=address, app_password=app_password, label=label)
        return [_newsletter()]

    monkeypatch.setattr(newsletters, "_fetch_messages", _fetch)
    provider = _Provider(
        ['{"stories": [{"title": "Agents that remember", "url": "https://news.example.com/agents", "blurb": "Memory across sessions."}]}']
    )

    items = fetch_newsletter_items({"url": "gmail:Newsletters", "last_fetched_at": None}, tmp_path, provider)

    assert captured == {"address": "me@gmail.com", "app_password": "app-pass", "label": "Newsletters"}
    assert items == [
        {
            "url": "https://news.example.com/agents",
            "title": "Agents that remember",
            "summary": "via Morning Brief: Memory across sessions.",
            "published_at": "2026-12-08T06:00:00+00:00",
        }
    ]
    assert "[agents that remember](https://news.example.com/agents)" in provider.prompts[0]


class _ByNewsletterProvider(Provider):
    """Answers by which newsletter the prompt is about, since newsletters
    are read in parallel and calls arrive in no fixed order."""

    def __init__(self, answers: dict[str, str]):
        self.answers = answers

    def complete(self, prompt: str) -> str:
        return next(answer for name, answer in self.answers.items() if f'("{name}")' in prompt)


def _from(sender: str) -> EmailMessage:
    msg = _newsletter()
    msg.replace_header("From", sender)
    return msg


def test_one_unreadable_newsletter_is_skipped_not_fatal(tmp_path: Path, monkeypatch):
    _config(tmp_path)
    monkeypatch.setattr(newsletters, "_fetch_messages", lambda *a: [_from("Bad <a@x.com>"), _from("Good <b@x.com>")])
    provider = _ByNewsletterProvider(
        {"Bad": "not json", "Good": '{"stories": [{"title": "B", "url": "https://news.example.com/b", "blurb": ""}]}'}
    )
    items = fetch_newsletter_items({"url": "gmail:Newsletters"}, tmp_path, provider)

    assert [i["url"] for i in items] == ["https://news.example.com/b"]
    assert items[0]["summary"] == "via Good"


def test_newsletters_are_read_in_parallel_and_keep_label_order(tmp_path: Path, monkeypatch):
    # Every call waits at a barrier for all the others, so this only
    # finishes if the provider calls really overlap.
    names = ["One", "Two", "Three"]
    barrier = threading.Barrier(len(names), timeout=5)

    class _Overlapping(Provider):
        def complete(self, prompt: str) -> str:
            barrier.wait()
            name = next(n for n in names if f'("{n}")' in prompt)
            return json.dumps({"stories": [{"title": name, "url": f"https://news.example.com/{name}", "blurb": ""}]})

    _config(tmp_path)
    monkeypatch.setattr(newsletters, "_fetch_messages", lambda *a: [_from(f"{n} <{n}@x.com>") for n in names])
    items = fetch_newsletter_items({"url": "gmail:Newsletters"}, tmp_path, _Overlapping())

    assert [i["title"] for i in items] == names


def test_missing_gmail_credentials_is_a_source_level_error(tmp_path: Path):
    _config(tmp_path, gmail=False)
    with pytest.raises(NewsletterFetchError, match="gmail.address"):
        fetch_newsletter_items({"url": "gmail:Newsletters"}, tmp_path, _Provider([]))


def test_since_reads_from_last_fetch_or_looks_back_on_first_run():
    assert _since({"last_fetched_at": "2026-12-01T08:00:00+00:00"}).day == 1
    first = _since({"last_fetched_at": None})
    from datetime import datetime, timedelta, timezone

    assert abs((datetime.now(timezone.utc) - first) - timedelta(days=newsletters.FIRST_RUN_LOOKBACK_DAYS)) < timedelta(minutes=1)


def test_imap_utf7_encodes_non_ascii_labels_the_way_gmail_names_them():
    # Values are Gmail's own LIST output for these labels.
    assert newsletters._imap_utf7("Newsletters") == "Newsletters"
    assert newsletters._imap_utf7("订阅") == "&i6KWBQ-"
    assert newsletters._imap_utf7("学习/claude code") == "&W2ZOYA-/claude code"
    assert newsletters._imap_utf7("R&D") == "R&-D"
