"""Which URL a fetched page says it is. Two links to the same article often
differ (a newsletter's short link vs the full one, each with its own
tracking query), so comparing the raw strings misses duplicates. A page's
own rel=canonical link (RFC 6596) names the one URL its publisher considers
the article's address, whichever link led to it.
"""

import re
from urllib.parse import urldefrag, urljoin, urlsplit

from lxml import etree
from lxml import html as lxml_html

# rel=canonical only counts inside <head> (Google ignores it elsewhere), so
# only the head is parsed: a library scan reads every saved page's HTML.
HEAD_END = re.compile(r"</head\s*>", re.IGNORECASE)


def _is_site_root(url: str) -> bool:
    return urlsplit(url).path in ("", "/")


def canonical_url(html: str, final_url: str) -> str:
    """The page's rel=canonical URL, resolved against the URL it was served
    from (after redirects); that URL itself when the page declares none.

    A canonical pointing at the site's home page from any other page is a
    common CMS misconfiguration, not a claim that the article is the home
    page, so it is ignored: trusting it would make every article on that
    site a duplicate of every other."""
    head_end = HEAD_END.search(html)
    try:
        tree = lxml_html.fromstring(html[: head_end.end()] if head_end else html)
    except (etree.ParserError, ValueError):
        return final_url
    for link in tree.iter("link"):
        if "canonical" in (link.get("rel") or "").lower().split() and (link.get("href") or "").strip():
            url = urldefrag(urljoin(final_url, link.get("href").strip())).url
            if url.startswith(("http://", "https://")) and (_is_site_root(final_url) or not _is_site_root(url)):
                return url
    return final_url
