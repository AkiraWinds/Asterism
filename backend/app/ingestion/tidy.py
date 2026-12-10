"""AI tidy pass for freshly extracted content: drops the page chrome an extractor keeps
around an article (event labels, "Loading slides…", button text, a byline split across
lines, the repeated title) and turns the byline into one italic line at the top.

No rule can tell "Read the talk" (a button) from a one-line paragraph, so the model judges
it (AGENTS.md principle 5). But the model only picks line numbers to delete; it never
rewrites the article, so a bad answer can drop a stray line but can't paraphrase or invent
content, and an answer that would cut a large share of the text is ignored. Only the first and last EDGE_LINES lines are shown, because that's where
chrome lives, and it keeps the call cheap on long pages. Any failure keeps the content as
extracted: tidying is a nicety, never a reason to fail a capture.
"""

import logging
from pathlib import Path

from app.analysis.parsing import extract_json
from app.providers.factory import build_provider
from app.repositories.config_repository import load_config

logger = logging.getLogger(__name__)

EDGE_LINES = 40
# Chrome is a few short lines. An answer that would cut more than this share of the text is
# discarded rather than trusted.
MAX_REMOVED_FRACTION = 0.2

TIDY_PROMPT_TEMPLATE = (
    "Below are numbered lines from the start and end of an article extracted from a web "
    "page titled {title}. List the lines that are page chrome, not part of the article: "
    "UI text (loading messages, button or link labels such as 'Read more', 'Share', "
    "'Subscribe'), navigation, event or section labels, standalone timestamps or durations, "
    "the article's own title heading (it is shown separately), and the lines of the byline. "
    "When unsure, keep the line. If there is a byline, also give it as one short line "
    "(author, organization, date; whatever is present).\n"
    'Return only JSON: {{"remove": [line numbers], "byline": "..." or null}}\n\n{lines}'
)


def tidy_content(content: str, title: str, data_root: Path) -> str:
    lines = content.split("\n")
    shown = sorted(set(range(min(EDGE_LINES, len(lines)))) | set(range(max(0, len(lines) - EDGE_LINES), len(lines))))
    numbered = "\n".join(f"{i}: {lines[i]}" for i in shown if lines[i].strip())
    try:
        provider = build_provider(load_config(data_root), data_root)
        answer = extract_json(provider.complete(TIDY_PROMPT_TEMPLATE.format(title=title, lines=numbered)))
        remove = {int(i) for i in answer.get("remove") or []} & set(shown)
        byline = (answer.get("byline") or "").strip()
    except Exception as exc:  # noqa: BLE001 - see module docstring: never fail a capture
        logger.warning("Tidy pass skipped: %s", exc)
        return content
    if sum(len(lines[i]) for i in remove) > MAX_REMOVED_FRACTION * len(content):
        logger.warning("Tidy pass skipped: it would remove too much of the text")
        return content
    kept = "\n".join(line for i, line in enumerate(lines) if i not in remove).strip()
    return f"*{byline}*\n\n{kept}" if byline else kept
