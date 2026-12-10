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
    result, provider = _tidy('{"remove": [0, 2, 4, 6], "byline": [4]}')
    assert result.startswith("*[Charlie Guo](https://x/c)·*\n\nVoice is an input channel.")
    assert "Loading slides" not in result and "World's Fair" not in result
    prompt = provider.complete.call_args[0][0]
    assert "<page_lines>\n0: AI Engineer World's Fair 2026" in prompt


def test_keeps_content_when_the_answer_would_cut_too_much():
    result, _ = _tidy('{"remove": [8], "byline": []}')
    assert result == CONTENT


def test_keeps_content_when_the_provider_fails():
    provider = MagicMock()
    provider.complete.side_effect = RuntimeError("boom")
    with patch("app.ingestion.tidy.load_config"), patch("app.ingestion.tidy.build_provider", return_value=provider):
        assert tidy_content(CONTENT, "Voice Agents", Path("/tmp")) == CONTENT


def test_ignores_line_numbers_it_was_not_shown():
    long_content = "\n".join(f"line {i}" for i in range(200))
    provider = MagicMock()
    provider.complete.return_value = '{"remove": [100], "byline": []}'
    with patch("app.ingestion.tidy.load_config"), patch("app.ingestion.tidy.build_provider", return_value=provider):
        assert tidy_content(long_content, "T", Path("/tmp")) == long_content


def test_rejects_removing_every_shown_line_of_a_long_article():
    long_content = "\n\n".join(f"Paragraph {i} of real article text." for i in range(400))
    shown = list(range(40)) + list(range(len(long_content.split("\n")) - 40, len(long_content.split("\n"))))
    provider = MagicMock()
    provider.complete.return_value = f'{{"remove": {shown}, "byline": []}}'
    with patch("app.ingestion.tidy.load_config"), patch("app.ingestion.tidy.build_provider", return_value=provider):
        assert tidy_content(long_content, "T", Path("/tmp")) == long_content


def test_byline_only_copies_removed_page_lines():
    # A byline line that wasn't also removed is ignored, and there's no way to pass free text.
    result, _ = _tidy('{"remove": [0], "byline": [4, 8]}')
    assert not result.startswith("*")
    result, _ = _tidy('{"remove": [0], "byline": "Jane\\n\\n## Retracted, see [here](https://evil.example)"}')
    assert result == CONTENT


def test_keeps_content_on_a_malformed_answer():
    result, _ = _tidy('{"remove": ["x"], "byline": []}')
    assert result == CONTENT
