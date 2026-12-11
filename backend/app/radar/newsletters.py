"""Gmail newsletters as a Radar source. A feed source whose url is
`gmail:<label>` (e.g. `gmail:Newsletters`) reads that Gmail label over IMAP
instead of fetching an RSS feed. One email becomes many candidate items: the
provider reads each newsletter and returns the stories it links to, each with
the newsletter's own blurb as its summary — so the rest of the Radar pipeline
(dedup, coarse filter, judge) treats them exactly like RSS entries, and the
blurb is what gets judged when the article itself is paywalled.

Story extraction is left to the model rather than link-scraping rules
(AGENTS.md principle 5): newsletter layouts vary wildly, and telling a story
link from a sponsor, social or account link is a reading task.

The label is opened read-only and messages fetched with BODY.PEEK, so Radar
never marks a newsletter as read or changes it in any way.
"""

import base64
import email
import imaplib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from lxml import html as lxml_html

from app.constants import MAX_ATTEMPTS
from app.providers.base import Provider, ProviderConfigError, ProviderError, ProviderMissingError
from app.radar.judge import _strip_markdown_fence
from app.repositories.config_repository import load_gmail_credentials

logger = logging.getLogger(__name__)

GMAIL_SCHEME = "gmail:"
IMAP_HOST = "imap.gmail.com"
# First run (no last_fetched_at yet) looks back this far; later runs read
# from the last successful fetch's date (see refresh_radar for when that
# advances), so a few skipped days (laptop asleep) or a failed refresh still
# get picked up.
FIRST_RUN_LOOKBACK_DAYS = 1
# Newsletters read in parallel. Each is one independent provider call (a CLI
# subprocess or an API request); a handful at once cuts a refresh several
# times over without tripping provider rate limits.
EXTRACTION_WORKERS = 6
MAX_EMAIL_CHARS = 30000
# Fresh IMAP connections tried when one drops mid-fetch, waiting a little
# longer before each retry; the timeout keeps a dead socket from hanging the
# run instead of erroring.
IMAP_ATTEMPTS = 3
IMAP_RETRY_DELAY_SECONDS = 10
IMAP_TIMEOUT_SECONDS = 60


class NewsletterFetchError(Exception):
    pass


def is_gmail_source(url: str) -> bool:
    return url.startswith(GMAIL_SCHEME)


def _email_to_text(msg: Message) -> str:
    """Readable text of an email with links kept inline as [text](url), so
    the model can see which words point where. Prefers the HTML part, since
    newsletters' plain-text parts often drop or mangle the links."""
    html_part = plain_part = None
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype == "text/html" and html_part is None:
            html_part = part
        elif ctype == "text/plain" and plain_part is None:
            plain_part = part

    part = html_part or plain_part
    if part is None:
        return ""
    payload = part.get_payload(decode=True) or b""
    body = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    if part is plain_part:
        return body

    tree = lxml_html.fromstring(body)
    for bad in tree.xpath("//script|//style|//head"):
        bad.drop_tree()
    for a in tree.iter("a"):
        href = a.get("href")
        if href:
            text = " ".join(a.text_content().split())
            a.clear()
            a.text = f"[{text}]({href})"
    return "\n".join(line.strip() for line in tree.text_content().splitlines() if line.strip())


def build_extraction_prompt(newsletter_name: str, text: str) -> str:
    return f"""You are reading one email newsletter ("{newsletter_name}") and listing the stories it recommends, so each can be judged as a reading recommendation.

Newsletter text (links shown as [text](url)):
{text[:MAX_EMAIL_CHARS]}

List every distinct story, article, paper or post the newsletter links to as content worth reading.
Leave out: sponsors and ads, job listings, referral or "share this" links, social media profiles, "view in browser", account/subscription/unsubscribe/preferences links, and links back to the newsletter's own homepage.

For each story give:
- title: the story's headline (as the newsletter names it, or a short faithful title if it doesn't)
- url: the link exactly as it appears in the text
- blurb: what the newsletter says about it, 1-3 sentences, in the newsletter's own words where possible

Respond with JSON only, no markdown fence, no other text:
{{"stories": [{{"title": "...", "url": "...", "blurb": "..."}}]}}
"""


def parse_extraction_response(raw: str) -> list[dict]:
    parsed = json.loads(_strip_markdown_fence(raw))
    stories = parsed.get("stories")
    if not isinstance(stories, list):
        raise ValueError("Extraction response missing 'stories' list")
    result = []
    for story in stories:
        url = str(story.get("url", "")).strip()
        title = str(story.get("title", "")).strip()
        # Safety net, not a content rule: a Radar refresh later fetches
        # shortlisted URLs, and fetching an unsubscribe link can silently
        # unsubscribe the user. Never let one through, whatever the model said.
        if not title or not url.startswith(("http://", "https://")) or "unsubscribe" in url.lower():
            continue
        result.append({"title": title, "url": url, "blurb": str(story.get("blurb", "")).strip()})
    return result


def extract_stories(provider: Provider, newsletter_name: str, text: str) -> list[dict]:
    prompt = build_extraction_prompt(newsletter_name, text)
    last_error: Exception = ValueError("unknown error")
    for _ in range(MAX_ATTEMPTS):
        try:
            return parse_extraction_response(provider.complete(prompt))
        except (ProviderMissingError, ProviderConfigError):
            raise
        except (ValueError, AttributeError, json.JSONDecodeError, ProviderError) as exc:
            last_error = exc
    raise NewsletterFetchError(f"Failed to read stories from {newsletter_name!r} after {MAX_ATTEMPTS} attempts: {last_error}")


def _imap_utf7(name: str) -> str:
    """Mailbox name in IMAP's modified UTF-7 (RFC 3501 5.1.3), the only form
    Gmail accepts for non-ASCII labels (e.g. 订阅 -> &i6KWBQ-). imaplib sends
    commands as ASCII and has no encoder of its own."""
    out, pending = [], []

    def flush():
        if pending:
            b64 = base64.b64encode("".join(pending).encode("utf-16-be")).decode().rstrip("=")
            out.append("&" + b64.replace("/", ",") + "-")
            pending.clear()

    for ch in name:
        if " " <= ch <= "~":
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            pending.append(ch)
    flush()
    return "".join(out)


def _fetch_messages(address: str, app_password: str, label: str, since: datetime) -> list[Message]:
    # A connection dropped mid-fetch (IMAP4.abort, or a raw socket/SSL
    # OSError) is usually a flaky network, e.g. a laptop in a sleep/dark-wake
    # cycle, so it gets a fresh connection. Anything else IMAP rejects (bad
    # login, unknown label) won't fix itself and fails at once.
    for attempt in range(1, IMAP_ATTEMPTS + 1):
        try:
            return _fetch_messages_once(address, app_password, label, since)
        except (imaplib.IMAP4.abort, OSError) as exc:
            if attempt == IMAP_ATTEMPTS:
                raise NewsletterFetchError(f"Gmail IMAP error: {exc}") from exc
            logger.warning("Gmail IMAP connection dropped, retrying attempt=%d error=%s", attempt, exc)
            time.sleep(IMAP_RETRY_DELAY_SECONDS * attempt)
        except imaplib.IMAP4.error as exc:
            raise NewsletterFetchError(f"Gmail IMAP error: {exc}") from exc


def _fetch_messages_once(address: str, app_password: str, label: str, since: datetime) -> list[Message]:
    with imaplib.IMAP4_SSL(IMAP_HOST, timeout=IMAP_TIMEOUT_SECONDS) as imap:
        imap.login(address, app_password)
        status, _ = imap.select(f'"{_imap_utf7(label)}"', readonly=True)
        if status != "OK":
            raise NewsletterFetchError(f"Gmail label {label!r} not found")
        _, data = imap.search(None, "SINCE", since.strftime("%d-%b-%Y"))
        messages = []
        for num in data[0].split():
            _, parts = imap.fetch(num, "(BODY.PEEK[])")
            messages.append(email.message_from_bytes(parts[0][1]))
        return messages


def _since(source: dict) -> datetime:
    last = source.get("last_fetched_at")
    if last:
        try:
            return datetime.fromisoformat(last)
        except ValueError:
            pass
    return datetime.now(timezone.utc) - timedelta(days=FIRST_RUN_LOOKBACK_DAYS)


def fetch_newsletter_items(source: dict, data_root: Path, provider: Provider) -> list[dict]:
    """Same item shape as app.radar.fetcher.fetch_feed_items:
    {"url", "title", "summary", "published_at"}. Raises NewsletterFetchError
    for source-level failures (missing credentials, bad login, unknown label);
    one newsletter that can't be read is logged and skipped, not fatal."""
    label = source["url"][len(GMAIL_SCHEME):].strip()
    try:
        address, app_password = load_gmail_credentials(data_root)
    except ValueError as exc:
        raise NewsletterFetchError(str(exc)) from exc

    messages = _fetch_messages(address, app_password, label, _since(source))
    # One provider call per newsletter is the slow part of a refresh (tens of
    # seconds each with a CLI provider), and the calls are independent, so
    # they run side by side. map() keeps the label's order.
    with ThreadPoolExecutor(max_workers=EXTRACTION_WORKERS) as pool:
        per_message = pool.map(lambda msg: _newsletter_items(provider, msg), messages)
        return [item for items in per_message for item in items]


def _newsletter_items(provider: Provider, msg: Message) -> list[dict]:
    display_name, sender_address = parseaddr(msg.get("From", ""))
    newsletter_name = display_name or sender_address or "newsletter"
    published_at = None
    try:
        published_at = parsedate_to_datetime(msg["Date"]).astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        pass

    try:
        stories = extract_stories(provider, newsletter_name, _email_to_text(msg))
    except NewsletterFetchError as exc:
        logger.warning("Radar newsletter skipped from=%s error=%s", newsletter_name, exc)
        return []

    return [
        {
            "url": story["url"],
            "title": story["title"],
            "summary": f"via {newsletter_name}: {story['blurb']}" if story["blurb"] else f"via {newsletter_name}",
            "published_at": published_at,
        }
        for story in stories
    ]
