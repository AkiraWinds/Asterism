"""Prompt text for the watchlist."""


def build_definition_prompt(term: str) -> str:
    return f"Give a concise 1-2 sentence definition of the term: {term}"
