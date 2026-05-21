from __future__ import annotations

import logging

import httpx

from outbound.config import get_settings

log = logging.getLogger(__name__)


def send_slack_alert(text: str) -> bool:
    """Best-effort Slack alert. Returns True on success.

    Silently no-ops if SLACK_WEBHOOK_URL is unset — printing to stderr instead.
    """
    settings = get_settings()
    if not settings.slack_webhook_url:
        log.warning("[ALERT no slack configured]: %s", text)
        return False
    try:
        resp = httpx.post(settings.slack_webhook_url, json={"text": text}, timeout=10.0)
        if resp.status_code >= 300:
            log.warning("Slack alert returned %s: %s", resp.status_code, resp.text)
            return False
        return True
    except httpx.RequestError as e:
        log.warning("Slack alert failed: %s", e)
        return False
