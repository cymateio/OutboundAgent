from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field


class Settings(BaseModel):
    smartlead_api_key: str = ""
    smartlead_base_url: str = "https://server.smartlead.ai/api/v1"
    smartprospect_base_url: str = "https://prospect-api.smartlead.ai/api/v1"
    smartsenders_base_url: str = "https://smart-senders.smartlead.ai/api/v1"
    anthropic_api_key: str = ""
    slack_webhook_url: str = ""

    brief_dir: Path = Field(default_factory=lambda: Path("./brief"))
    db_path: Path = Field(default_factory=lambda: Path("./outbound.db"))

    webhook_host: str = "0.0.0.0"
    webhook_port: int = 8080

    sender_timezone: str = "America/Los_Angeles"
    sender_from_hour: int = 9
    sender_to_hour: int = 17
    max_emails_per_day_per_inbox: int = 30

    health_score_threshold: float = 0.6
    classifier_confidence_threshold: float = 0.85

    ai_ark_mcp_url: str = ""

    copy_model: str = "claude-opus-4-7"
    classifier_model: str = "claude-haiku-4-5-20251001"
    responder_model: str = "claude-opus-4-7"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv()
    return Settings(
        smartlead_api_key=os.getenv("SMARTLEAD_API_KEY", ""),
        smartlead_base_url=os.getenv("SMARTLEAD_BASE_URL", "https://server.smartlead.ai/api/v1"),
        smartprospect_base_url=os.getenv("SMARTPROSPECT_BASE_URL", "https://prospect-api.smartlead.ai/api/v1"),
        smartsenders_base_url=os.getenv("SMARTSENDERS_BASE_URL", "https://smart-senders.smartlead.ai/api/v1"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        slack_webhook_url=os.getenv("SLACK_WEBHOOK_URL", ""),
        brief_dir=Path(os.getenv("BRIEF_DIR", "./brief")).resolve(),
        db_path=Path(os.getenv("OUTBOUND_DB_PATH", "./outbound.db")).resolve(),
        webhook_host=os.getenv("WEBHOOK_HOST", "0.0.0.0"),
        webhook_port=int(os.getenv("WEBHOOK_PORT", "8080")),
        sender_timezone=os.getenv("SENDER_TIMEZONE", "America/Los_Angeles"),
        sender_from_hour=int(os.getenv("SENDER_FROM_HOUR", "9")),
        sender_to_hour=int(os.getenv("SENDER_TO_HOUR", "17")),
        max_emails_per_day_per_inbox=int(os.getenv("MAX_EMAILS_PER_DAY_PER_INBOX", "30")),
        health_score_threshold=float(os.getenv("HEALTH_SCORE_THRESHOLD", "0.6")),
        classifier_confidence_threshold=float(os.getenv("CLASSIFIER_CONFIDENCE_THRESHOLD", "0.85")),
        ai_ark_mcp_url=os.getenv("AI_ARK_MCP_URL", ""),
    )


def reset_settings_cache() -> None:
    get_settings.cache_clear()
