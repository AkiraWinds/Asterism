"""Which URL a fetched page says it is. Two links to the same article often
differ (a newsletter's short link vs the full one, each with its own
tracking query), so comparing the raw strings misses duplicates. A page's
own rel=canonical link (RFC 6596) names the one URL its publisher considers
the article's address, whichever link led to it.
"""

from urllib.parse import urldefrag, urljoin

from lxml import etree
from lxml import html as lxml_html


def canonical_url(html: str, final_url: str) -> str:
    """The page's rel=canonical URL, resolved against the URL it was served
    from (after redirects); that URL itself when the page declares none."""
    try:
        tree = lxml_html.fromstring(html)
    except (etree.ParserError, ValueError):
        return final_url
    for link in tree.iter("link"):
        if "canonical" in (link.get("rel") or "").lower().split() and (link.get("href") or "").strip():
            url = urldefrag(urljoin(final_url, link.get("href").strip())).url
            if url.startswith(("http://", "https://")):
                return url
    return final_url
