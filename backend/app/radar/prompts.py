"""Prompt text for Radar: scoring one article, and listing a newsletter's stories."""

MAX_EMAIL_CHARS = 30000


def build_judge_prompt(article_text: str, source_name: str, interest_terms: list[str]) -> str:
    terms = ", ".join(interest_terms) if interest_terms else "(no specific interests recorded yet)"
    return f"""You are scoring one article as a candidate recommendation for a user's personal knowledge base.

Source: {source_name}
User's known interests: {terms}

Article text:
{article_text[:8000]}

Score this article on two independent dimensions, each 0.0 to 1.0:

1. relevance_score: how well this article matches the user's known interests above. 1.0 = directly on-topic, 0.0 = unrelated.

2. quality_score: how substantive this article is, considering:
   - depth and comprehensiveness of the treatment (not just length)
   - originality (new research/analysis/argument vs. rehashing something well-covered elsewhere)
   - evidence and rigor (backed by data/experiments/citations vs. pure opinion)
   - signal-to-noise (dense and information-rich vs. padded or clickbait-structured)
   - the source it's from, as context for what this publication typically produces (do not use source name alone as a shortcut — judge this article's actual content)
   1.0 = deep, original, rigorous. 0.0 = thin, derivative, or promotional.

Respond with JSON only, no markdown fence, no other text:
{{"relevance_score": <float>, "quality_score": <float>, "reasoning": "<one sentence explaining both scores>"}}
"""


def build_newsletter_prompt(newsletter_name: str, text: str) -> str:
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
