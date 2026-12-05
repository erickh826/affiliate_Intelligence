from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _clear_pexels_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
