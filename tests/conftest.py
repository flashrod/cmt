"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from pipeline import draft_llm


@pytest.fixture(autouse=True)
def isolate_llm_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the suite away from any real .env file or developer API key.

    Without this, a laptop with a populated .env could make the "missing
    variables" tests pass or fail depending on the machine.
    """

    monkeypatch.setattr(draft_llm, "_dotenv_loaded", True)
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    draft_llm.reset_stats()
    draft_llm.set_request_interval(0.0)
