import os
import time
from typing import Any

import requests
from anthropic import Anthropic

from app.config import config

_client: Anthropic | None = None


def get_llm_client() -> Anthropic:
    """Lazily create and cache the Anthropic client."""
    global _client
    if _client is None:
        _client = Anthropic()
    return _client


def compute_cost(
    tier: str,
    input_tokens: int,
    output_tokens: int,
    pricing_cfg: dict[str, Any] | None = None,
) -> float:
    """Compute USD cost from token counts and configured per-1M-token prices."""
    pricing = (pricing_cfg or config["pricing"])[tier]
    input_cost = (input_tokens * float(pricing["input"])) / 1_000_000.0
    output_cost = (output_tokens * float(pricing["output"])) / 1_000_000.0
    return round(input_cost + output_cost, 8)


def _call_openai_compatible(
    prompt: str, model_name: str, max_tokens: int
) -> tuple[str, int, int]:
    llm_cfg = config.get("llm", {})
    base_url = llm_cfg.get("base_url", "https://api.groq.com/openai/v1").rstrip("/")
    api_key_env = llm_cfg.get("api_key_env", "GROQ_API_KEY")
    api_key = os.getenv(api_key_env, "")
    if not api_key:
        raise RuntimeError(f"Missing API key in environment variable: {api_key_env}")

    for attempt in range(4):
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model_name,
                "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )
        if resp.status_code == 429 and attempt < 3:
            wait_s = float(resp.headers.get("Retry-After", 5 * (attempt + 1)))
            time.sleep(min(wait_s, 30.0))
            continue
        resp.raise_for_status()
        break
    data = resp.json()
    answer = data["choices"][0]["message"]["content"].strip()
    usage = data.get("usage", {})
    input_tokens = int(usage.get("prompt_tokens", 0))
    output_tokens = int(usage.get("completion_tokens", 0))
    return answer, input_tokens, output_tokens


def _call_anthropic(
    prompt: str, model_name: str, max_tokens: int, client: Anthropic | None
) -> tuple[str, int, int]:
    llm_client = client or get_llm_client()
    message = llm_client.messages.create(
        model=model_name,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    text_parts = [
        block.text for block in message.content if getattr(block, "type", None) == "text"
    ]
    answer = "\n".join(text_parts).strip()
    input_tokens = int(message.usage.input_tokens)
    output_tokens = int(message.usage.output_tokens)
    return answer, input_tokens, output_tokens


def generate_answer(
    prompt: str,
    tier: str = "large",
    client: Anthropic | None = None,
    max_tokens: int = 1024,
) -> dict[str, Any]:
    """Call the configured LLM provider and return answer, usage, and cost."""
    model_name = config["models"][tier]
    provider = config.get("llm", {}).get("provider", "anthropic")

    if client is not None or provider == "anthropic":
        answer, input_tokens, output_tokens = _call_anthropic(
            prompt, model_name, max_tokens, client
        )
    elif provider == "openai_compatible":
        answer, input_tokens, output_tokens = _call_openai_compatible(
            prompt, model_name, max_tokens
        )
    else:
        raise ValueError(f"Unsupported LLM provider: {provider}")

    cost_usd = compute_cost(tier, input_tokens, output_tokens)

    return {
        "answer": answer,
        "model": model_name,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
    }
