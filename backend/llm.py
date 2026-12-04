"""
Shared plain-text LLM call with a hard time budget.

call_llm() never raises: on AI switched off, no key, timeout or any error it
returns None, and the caller uses its deterministic fallback.
"""
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Optional

import httpx

from config import settings
from spot.note_reader import _LLM_POOL, llm_provider


def _gemini_text(prompt: str) -> str:
    import google.generativeai as genai

    genai.configure(api_key=settings.GEMINI_API_KEY)
    model = genai.GenerativeModel(
        model_name=settings.GEMINI_MODEL,
        generation_config={"temperature": 0.0},
    )
    return (model.generate_content(prompt).text or "").strip()


def _openai_text(prompt: str) -> str:
    with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
        resp = client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.OPENAI_MODEL,
                "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        resp.raise_for_status()
        return (resp.json()["choices"][0]["message"].get("content") or "").strip()


def call_llm(prompt: str, timeout: Optional[float] = None) -> Optional[str]:
    """Return the model's text reply, or None if the AI is off, slow or failing."""
    provider = llm_provider()
    if provider is None:
        return None
    fn = _gemini_text if provider == "gemini" else _openai_text
    future = _LLM_POOL.submit(fn, prompt)
    try:
        text = future.result(timeout=timeout or settings.LLM_TIMEOUT_SECONDS)
    except FuturesTimeoutError:
        future.cancel()
        return None
    except Exception:  # noqa: BLE001 - any AI failure means "use the fallback"
        return None
    return text or None


def warm_up() -> None:
    """One tiny call at startup, so the first real AI answer in a demo isn't the
    slow one (SDK import, connection and model load). Never raises; does nothing
    when the AI is off."""
    if llm_provider() is not None:
        call_llm("Reply with the single word OK.", timeout=30)
