"""Whether a saved page is only a paywall preview of its article.

A paywalled page fetched without the reader's login still extracts to
"enough" text (the free opening paragraphs), so length alone can't tell it
apart from a short article. Two things the page itself says can:

1. The publisher's own paywall flag: schema.org `isAccessibleForFree: false`,
   which Google asks paywalled sites to declare (Medium does). It describes
   the article, not the visitor, so a subscriber's full copy carries it too:
   it only says the check is worth making.
2. The article's length as the page states it, `"wordCount": N`. Medium puts
   it in its embedded page data rather than its schema.org markup. Only a
   page that states exactly one count is trusted, so a page listing other
   articles' counts (recommendations) is never compared against the wrong one.

Deliberately Medium-scoped for now (Kepler, 2026-12-11): other sites can get
their own signal when one is needed.
"""

import re

_PAYWALLED_RE = re.compile(r'isAccessibleForFree\\?"\s*:\s*\\?"?false\b', re.IGNORECASE)
_WORD_COUNT_RE = re.compile(r'"wordCount"\s*:\s*(\d+)')

# A full copy extracts to roughly the stated count (images and links add a
# little, captions may drop a little); a preview to a small fraction of it.
COMPLETE_RATIO = 0.6


def is_paywall_preview(html: str, content: str) -> bool:
    if not _PAYWALLED_RE.search(html):
        return False
    counts = {int(n) for n in _WORD_COUNT_RE.findall(html)}
    if len(counts) != 1:
        return False
    return len(content.split()) < COMPLETE_RATIO * counts.pop()
