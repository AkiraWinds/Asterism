from typing import Iterator

import anthropic
from langfuse import get_client, observe

from app.providers.base import Provider, ProviderConfigError, ProviderError
from app.tracing import LLM_GENERATION, record_llm_input

MODEL = "claude-sonnet-4-5"
MAX_TOKENS = 4096


def _record_usage(usage) -> None:
    details = {
        "input": usage.input_tokens,
        "output": usage.output_tokens,
        "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None),
        "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", None),
    }
    get_client().update_current_generation(
        usage_details={key: value for key, value in details.items() if isinstance(value, int)},
    )


class AnthropicApiProvider(Provider):
    def __init__(self, api_key: str):
        self._api_key = api_key

    @observe(name=LLM_GENERATION, as_type="generation", capture_input=False)
    def complete(self, prompt: str) -> str:
        record_llm_input(prompt, model=MODEL, provider="api_anthropic")
        client = anthropic.Anthropic(api_key=self._api_key)

        try:
            response = client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.AuthenticationError as exc:
            raise ProviderConfigError(str(exc)) from exc
        except anthropic.APIError as exc:
            raise ProviderError(str(exc)) from exc

        _record_usage(response.usage)
        return "".join(block.text for block in response.content if block.type == "text").strip()

    @observe(name=LLM_GENERATION, as_type="generation", capture_input=False)
    def stream_complete(self, prompt: str) -> Iterator[str]:
        record_llm_input(prompt, model=MODEL, provider="api_anthropic")
        client = anthropic.Anthropic(api_key=self._api_key)

        try:
            with client.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
            ) as stream:
                yield from stream.text_stream
                _record_usage(stream.get_final_message().usage)
        except anthropic.AuthenticationError as exc:
            raise ProviderConfigError(str(exc)) from exc
        except anthropic.APIError as exc:
            raise ProviderError(str(exc)) from exc
