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
