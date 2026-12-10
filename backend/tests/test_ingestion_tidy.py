from pathlib import Path
from unittest.mock import MagicMock, patch

from app.ingestion.tidy import tidy_content

CONTENT = "\n".join(
    [
        "AI Engineer World's Fair 2026",  # 0
        "",
        "# Voice Agents",  # 2
        "",
        "[Charlie Guo](https://x/c)·",  # 4
        "",
        "Loading slides…",  # 6
        "",
        "Voice is an input channel. " * 20,  # 8
    ]
)


def _tidy(response: str) -> tuple[str, MagicMock]:
    provider = MagicMock()
    provider.complete.return_value = response
    with patch("app.ingestion.tidy.load_config"), patch("app.ingestion.tidy.build_provider", return_value=provider):
        return tidy_content(CONTENT, "Voice Agents", Path("/tmp")), provider


def test_removes_chosen_lines_and_puts_byline_on_top():
    result, provider = _tidy('{"remove": [0, 2, 4, 6], "byline": "Charlie Guo"}')
    assert result.startswith("*Charlie Guo*\n\nVoice is an input channel.")
    assert "Loading slides" not in result and "World's Fair" not in result
    assert "0: AI Engineer World's Fair 2026" in provider.complete.call_args[0][0]


def test_keeps_content_when_the_answer_would_cut_too_much():
    result, _ = _tidy('{"remove": [8], "byline": null}')
    assert result == CONTENT


def test_keeps_content_when_the_provider_fails():
    provider = MagicMock()
    provider.complete.side_effect = RuntimeError("boom")
    with patch("app.ingestion.tidy.load_config"), patch("app.ingestion.tidy.build_provider", return_value=provider):
        assert tidy_content(CONTENT, "Voice Agents", Path("/tmp")) == CONTENT


def test_ignores_line_numbers_it_was_not_shown():
    long_content = "\n".join(f"line {i}" for i in range(200))
    provider = MagicMock()
    provider.complete.return_value = '{"remove": [100], "byline": null}'
    with patch("app.ingestion.tidy.load_config"), patch("app.ingestion.tidy.build_provider", return_value=provider):
        assert tidy_content(long_content, "T", Path("/tmp")) == long_content
