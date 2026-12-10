from typing import Iterator

from langfuse.openai import openai  # drop-in: traces each call as a generation with model + token usage

from app.providers.base import Provider, ProviderConfigError, ProviderError
from app.tracing import LLM_GENERATION

MODEL = "gpt-6-luna"


class OpenAiApiProvider(Provider):
    def __init__(self, api_key: str):
        self._api_key = api_key

    def complete(self, prompt: str) -> str:
        client = openai.OpenAI(api_key=self._api_key)

        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                name=LLM_GENERATION,
            )
        except openai.AuthenticationError as exc:
            raise ProviderConfigError(str(exc)) from exc
        except openai.APIError as exc:
            raise ProviderError(str(exc)) from exc

        return (response.choices[0].message.content or "").strip()

    def stream_complete(self, prompt: str) -> Iterator[str]:
        client = openai.OpenAI(api_key=self._api_key)

        try:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                stream=True,
                # Final chunk carries token usage (and no choices) so the trace gets cost data.
                stream_options={"include_usage": True},
                name=LLM_GENERATION,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        except openai.AuthenticationError as exc:
            raise ProviderConfigError(str(exc)) from exc
        except openai.APIError as exc:
            raise ProviderError(str(exc)) from exc
