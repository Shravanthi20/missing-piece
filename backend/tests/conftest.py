"""Shared test setup: no test may reach a real Redis."""
import os

import pytest

os.environ["REDIS_URL"] = ""


@pytest.fixture(autouse=True)
def no_real_redis():
    """A test that wants the queue sets a fakeredis client itself (queue.use_client)."""
    from trust import queue  # imported here: each test file picks its own database first

    queue.use_client(None)
    yield
    queue.use_client(None)


@pytest.fixture(autouse=True)
def no_real_sarvam_chat(monkeypatch):
    """The voice reader's backup AI is never called for real in tests."""
    import llm

    def offline(prompt, timeout):
        raise RuntimeError("offline in tests")

    monkeypatch.setattr(llm, "_sarvam_text", offline)



@pytest.fixture(autouse=True)
def local_app_url(monkeypatch):
    """Customer links in tests use the default address, whatever APP_URL backend/.env has for a demo."""
    from config import settings
    from workflow import links

    monkeypatch.setattr(settings, "APP_URL", "http://localhost:5173")
    monkeypatch.setattr(links, "_public_origin", None)


@pytest.fixture(autouse=True)
def no_sarvam_cache(monkeypatch):
    """Tests never read or write the demo's saved Sarvam answers."""
    import sarvam_cache

    monkeypatch.setattr(sarvam_cache, "PATH", None)
