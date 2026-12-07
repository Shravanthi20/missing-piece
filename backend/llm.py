"""
Shared plain-text LLM call with a hard time budget.

call_llm() never raises: on AI switched off, no key, timeout or any error it
returns None, and the caller uses its deterministic fallback.

Every prompt is redacted (ai_guard.redact: phone numbers, emails, VINs) before it goes to
Gemini, OpenAI or Sarvam's chat model.
"""
from concurrent.futures import TimeoutError as FuturesTimeoutError
import time
from typing import Optional, Tuple

import httpx

from ai_guard import redact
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
    prompt = redact(prompt)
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


def _sarvam_text(prompt: str, timeout: float) -> str:
    import sarvam_cache

    k = sarvam_cache.key("https://api.sarvam.ai/v1/chat/completions", settings.SARVAM_LLM_MODEL, 0.1, prompt)
    return sarvam_cache.fetch("chat", k, lambda: _sarvam_chat(prompt, timeout))


def _sarvam_chat(prompt: str, timeout: float) -> str:
    resp = httpx.post(
        "https://api.sarvam.ai/v1/chat/completions",
        headers={"api-subscription-key": settings.SARVAM_API_KEY},
        json={"model": settings.SARVAM_LLM_MODEL, "temperature": 0.1, "messages": [{"role": "user", "content": prompt}]},
        timeout=timeout,
    )
    resp.raise_for_status()
    return (resp.json()["choices"][0]["message"].get("content") or "").strip()


PRIMARY_SHARE_SECONDS = 4.0  # with a second AI to fall back on, the first gets this long


def call_llm_named(prompt: str, timeout: float) -> Tuple[Optional[str], Optional[str]]:
    """(text, which AI answered: "Gemini", "OpenAI" or "Sarvam"), or (None, None).
    The configured AI first; if it fails (quota, outage, slow), Sarvam's chat model when a Sarvam
    key is set. Off when the AI layer is switched off."""
    if not settings.LLM_ENABLED:
        return None, None
    prompt = redact(prompt)
    start = time.monotonic()
    provider = llm_provider()
    backup = bool(settings.SARVAM_API_KEY)
    if provider is not None:
        text = call_llm(prompt, timeout=min(timeout, PRIMARY_SHARE_SECONDS) if backup else timeout)
        if text:
            return text, {"gemini": "Gemini", "openai": "OpenAI"}[provider]
    left = timeout - (time.monotonic() - start)
    if not backup or left < 1:
        return None, None
    future = _LLM_POOL.submit(_sarvam_text, prompt, left)
    try:
        text = future.result(timeout=left)
    except FuturesTimeoutError:
        future.cancel()
        return None, None
    except Exception:  # noqa: BLE001 - both failed: the keyword rules read it
        return None, None
    return (text, "Sarvam") if text else (None, None)


def warm_up() -> None:
    """One tiny call at startup, so the first real AI answer in a demo isn't the
    slow one (SDK import, connection and model load). Never raises; does nothing
    when the AI is off."""
    if llm_provider() is not None:
        call_llm("Reply with the single word OK.", timeout=30)
