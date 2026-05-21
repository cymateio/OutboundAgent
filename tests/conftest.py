from __future__ import annotations

import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def isolated_db_and_brief(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "outbound.db"
    monkeypatch.setenv("OUTBOUND_DB_PATH", str(db_path))
    monkeypatch.setenv("BRIEF_DIR", str(REPO_ROOT / "brief"))
    monkeypatch.setenv("SMARTLEAD_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")

    from outbound.config import reset_settings_cache
    from outbound.brief.loader import reset_brief_cache
    from outbound.db import init_db

    reset_settings_cache()
    reset_brief_cache()
    init_db(db_path)
    return db_path
