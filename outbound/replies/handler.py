from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from outbound.config import get_settings
from outbound.db import connect
from outbound.infra.alerts import send_slack_alert
from outbound.replies.classifier import Classification, classify_reply
from outbound.replies.responder import ReplyDraft, draft_reply
from outbound.smartlead.client import SmartleadClient

log = logging.getLogger(__name__)

AUTO_SEND_CATEGORIES = {"positive", "objection", "question"}
LABEL_AND_DROP_CATEGORIES = {"not_interested", "ooo", "spam"}
ESCALATE_CATEGORIES = {"referral", "unclear"}

SMARTLEAD_CATEGORY_MAP = {
    "positive": "Interested",
    "objection": "Interested",
    "question": "Interested",
    "referral": "Other",
    "not_interested": "Not Interested",
    "ooo": "Out of Office",
    "spam": "Not Interested",
    "unclear": "Other",
}

Action = Literal["sent", "escalated", "labeled_dropped", "skipped_safety", "noop_idempotent"]


def _already_processed(lead_id: int, message_id: str | None) -> bool:
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM replies_processed WHERE smartlead_lead_id = ? AND message_id IS ?",
            (lead_id, message_id),
        ).fetchone()
    return row is not None


def _recent_auto_reply_count(lead_id: int, window_hours: int) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM replies_processed "
            "WHERE smartlead_lead_id = ? AND action = 'sent' AND sent_at >= ?",
            (lead_id, cutoff),
        ).fetchone()
    return int(row["n"]) if row else 0


def _total_auto_reply_count(lead_id: int) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM replies_processed "
            "WHERE smartlead_lead_id = ? AND action = 'sent'",
            (lead_id,),
        ).fetchone()
    return int(row["n"]) if row else 0


def _record(
    *,
    lead_id: int,
    campaign_id: int,
    message_id: str | None,
    classification: Classification,
    action: Action,
    draft_body: str | None,
    sent_at: str | None,
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO replies_processed "
            "(smartlead_lead_id, smartlead_campaign_id, message_id, category, confidence, action, draft_body, sent_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                lead_id,
                campaign_id,
                message_id,
                classification.category,
                classification.confidence,
                action,
                draft_body,
                sent_at,
            ),
        )


async def handle_reply(
    *,
    campaign_id: int,
    lead_id: int,
    message_id: str | None = None,
) -> dict:
    """Orchestrate classification + routing for a single reply event.

    Returns a result dict describing the action taken.
    """
    settings = get_settings()

    if _already_processed(lead_id, message_id):
        log.info("Reply already processed lead=%s msg=%s", lead_id, message_id)
        return {"action": "noop_idempotent", "lead_id": lead_id}

    async with SmartleadClient() as sl:
        thread_resp = await sl.get_message_history(campaign_id, lead_id)
        thread_messages = (
            thread_resp.get("history", thread_resp)
            if isinstance(thread_resp, dict)
            else thread_resp
        ) or []

        classification = classify_reply(thread_messages if isinstance(thread_messages, list) else [])
        log.info(
            "Classified lead=%s -> %s (%.2f)",
            lead_id,
            classification.category,
            classification.confidence,
        )

        # Update lead category in Smartlead
        sl_category = SMARTLEAD_CATEGORY_MAP.get(classification.category, "Other")
        try:
            await sl.update_lead_category(campaign_id, lead_id, category=sl_category)
        except Exception as e:
            log.warning("Failed to update lead category: %s", e)

        # Drop-only categories
        if classification.category in LABEL_AND_DROP_CATEGORIES:
            _record(
                lead_id=lead_id,
                campaign_id=campaign_id,
                message_id=message_id,
                classification=classification,
                action="labeled_dropped",
                draft_body=None,
                sent_at=None,
            )
            return {"action": "labeled_dropped", "category": classification.category}

        # Always escalate categories
        if classification.category in ESCALATE_CATEGORIES:
            send_slack_alert(
                f":raising_hand: Reply needs review (lead {lead_id}, category={classification.category}, "
                f"conf={classification.confidence:.2f})\nReasoning: {classification.reasoning}"
            )
            _record(
                lead_id=lead_id,
                campaign_id=campaign_id,
                message_id=message_id,
                classification=classification,
                action="escalated",
                draft_body=None,
                sent_at=None,
            )
            return {"action": "escalated", "category": classification.category}

        # Auto-send-eligible categories — apply safety rails + confidence threshold
        if classification.category in AUTO_SEND_CATEGORIES:
            if classification.confidence < settings.classifier_confidence_threshold:
                draft = _try_draft(thread_messages, classification, None)
                send_slack_alert(
                    f":eyes: Low-confidence reply (lead {lead_id}, {classification.category} "
                    f"conf={classification.confidence:.2f}). Suggested draft:\n```{draft.body if draft else '(none)'}```"
                )
                _record(
                    lead_id=lead_id,
                    campaign_id=campaign_id,
                    message_id=message_id,
                    classification=classification,
                    action="escalated",
                    draft_body=draft.body if draft else None,
                    sent_at=None,
                )
                return {"action": "escalated", "reason": "low_confidence"}

            # Safety rails
            if _recent_auto_reply_count(lead_id, 24) >= 1:
                send_slack_alert(
                    f":no_entry: Skipping auto-reply for lead {lead_id}: already sent one in last 24h."
                )
                _record(
                    lead_id=lead_id,
                    campaign_id=campaign_id,
                    message_id=message_id,
                    classification=classification,
                    action="skipped_safety",
                    draft_body=None,
                    sent_at=None,
                )
                return {"action": "skipped_safety", "reason": "rate_limit_24h"}

            if _total_auto_reply_count(lead_id) >= 2:
                send_slack_alert(
                    f":no_entry: Skipping auto-reply for lead {lead_id}: already sent 2 in this thread. Human takeover."
                )
                _record(
                    lead_id=lead_id,
                    campaign_id=campaign_id,
                    message_id=message_id,
                    classification=classification,
                    action="skipped_safety",
                    draft_body=None,
                    sent_at=None,
                )
                return {"action": "skipped_safety", "reason": "max_thread_replies"}

            draft = _try_draft(thread_messages, classification, None)
            if draft is None or draft.confidence_to_send < settings.classifier_confidence_threshold:
                send_slack_alert(
                    f":eyes: Responder low confidence for lead {lead_id}. Draft:\n"
                    f"```{draft.body if draft else '(none)'}```"
                )
                _record(
                    lead_id=lead_id,
                    campaign_id=campaign_id,
                    message_id=message_id,
                    classification=classification,
                    action="escalated",
                    draft_body=draft.body if draft else None,
                    sent_at=None,
                )
                return {"action": "escalated", "reason": "responder_low_confidence"}

            # Find the stats_id from the most recent SENT message in the thread for the reply target
            stats_id = _find_stats_id(thread_messages)
            if not stats_id:
                send_slack_alert(
                    f":warning: Cannot reply to lead {lead_id} — no stats_id found in thread."
                )
                _record(
                    lead_id=lead_id,
                    campaign_id=campaign_id,
                    message_id=message_id,
                    classification=classification,
                    action="escalated",
                    draft_body=draft.body,
                    sent_at=None,
                )
                return {"action": "escalated", "reason": "missing_stats_id"}

            try:
                await sl.reply_to_thread(
                    campaign_id,
                    email_stats_id=stats_id,
                    email_body=draft.body,
                )
            except Exception as e:
                log.error("Failed to send reply: %s", e)
                send_slack_alert(f":x: Failed to send reply to lead {lead_id}: {e}")
                _record(
                    lead_id=lead_id,
                    campaign_id=campaign_id,
                    message_id=message_id,
                    classification=classification,
                    action="escalated",
                    draft_body=draft.body,
                    sent_at=None,
                )
                return {"action": "escalated", "reason": f"send_error: {e}"}

            now_iso = datetime.now(timezone.utc).isoformat()
            _record(
                lead_id=lead_id,
                campaign_id=campaign_id,
                message_id=message_id,
                classification=classification,
                action="sent",
                draft_body=draft.body,
                sent_at=now_iso,
            )
            return {
                "action": "sent",
                "category": classification.category,
                "body": draft.body,
            }

        # Fallthrough — shouldn't happen but be safe
        _record(
            lead_id=lead_id,
            campaign_id=campaign_id,
            message_id=message_id,
            classification=classification,
            action="escalated",
            draft_body=None,
            sent_at=None,
        )
        return {"action": "escalated", "reason": "unknown_category"}


def _try_draft(
    thread_messages: list, classification: Classification, lead: dict | None
) -> ReplyDraft | None:
    try:
        return draft_reply(thread_messages, classification, lead)
    except Exception as e:
        log.error("Drafting failed: %s", e)
        return None


def _find_stats_id(thread_messages: list[dict]) -> str | None:
    """Find the stats_id of the most recent SENT message in the thread to reply to."""
    for m in reversed(thread_messages):
        if (m.get("type") or "").upper() == "SENT":
            sid = m.get("stats_id") or m.get("email_stats_id")
            if sid:
                return str(sid)
    return None
