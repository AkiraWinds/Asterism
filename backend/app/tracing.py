"""Langfuse tracing (https://langfuse.com/docs/observability/sdk/overview).

Opt-in: the Langfuse client disables itself and sends nothing unless
LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are set, so a default local-first
install never ships captured source text anywhere.

Layout: every LLM call is a `generation` named LLM_GENERATION, emitted by the
provider layer so the name stays stable across providers (evaluators and
dashboards key on it). Purpose-named spans (`analyze-source`, `chat-turn`,
...) are `@observe`d at the unit-of-work and step functions and nest
automatically. Functions that take a Provider, AgentConfig or API key must use
`capture_input=False` — auto-captured args would serialize those secrets.
"""

import logging
import os

from langfuse import get_client

LLM_GENERATION = "llm-completion"

# A disabled client is never registered, so every get_client()/@observe builds
# a fresh one that warns about the missing keys, and every update_current_*
# warns about having no active span: dozens of lines per analysis. Every entry
# point (app.main via the routers, the scripts via build_provider) imports the
# provider modules, which import this one, before any traced call runs.
if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
    logging.getLogger("langfuse").setLevel(logging.ERROR)


def record_llm_input(prompt: str, model: str | None = None, **metadata) -> None:
    """Set input/model on the current `@observe(as_type="generation")` observation."""
    get_client().update_current_generation(
        input=[{"role": "user", "content": prompt}], model=model, metadata=metadata or None,
    )
