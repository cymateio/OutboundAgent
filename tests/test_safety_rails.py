"""Tests for the reply handler safety rails — max 1 auto-reply/24h and max 2 total per thread.

We stub out the LLM calls + Smartlead client to test only the routing/safety logic.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from outbound.db import connect
from outbound.replies.classifier import Classification


@pytest.fixture
def positive_classification() -> Classification:
    return Classification(
        category="positive",
        confidence=0.95,
        reasoning="They asked to schedule a call.",
    )


def _seed_prior_send(lead_id: int, hours_ago: float = 1.0, suffix: str = "") -> None:
    from datetime import timedelta
    sent_at = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    message_id = f"msg_prior_{lead_id}{suffix}"
    with connect() as conn:
        conn.execute(
            "INSERT INTO replies_processed "
            "(smartlead_lead_id, smartlead_campaign_id, message_id, category, confidence, action, draft_body, sent_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (lead_id, 99, message_id, "positive", 0.95, "sent", "prior reply", sent_at),
        )


@pytest.mark.asyncio
async def test_skips_when_already_replied_within_24h(positive_classification: Classification) -> None:
    lead_id = 1001
    _seed_prior_send(lead_id, hours_ago=2)

    from outbound.replies import handler as handler_mod

    fake_sl_cm = AsyncMock()
    fake_sl = AsyncMock()
    fake_sl.get_message_history = AsyncMock(return_value=[{"type": "REPLY", "email_body": "yes!"}])
    fake_sl.update_lead_category = AsyncMock(return_value={"ok": True})
    fake_sl.reply_to_thread = AsyncMock()
    fake_sl_cm.__aenter__ = AsyncMock(return_value=fake_sl)
    fake_sl_cm.__aexit__ = AsyncMock(return_value=None)

    with (
        patch.object(handler_mod, "SmartleadClient", return_value=fake_sl_cm),
        patch.object(handler_mod, "classify_reply", return_value=positive_classification),
        patch.object(handler_mod, "draft_reply", return_value=None),
    ):
        result = await handler_mod.handle_reply(
            campaign_id=99, lead_id=lead_id, message_id="msg_new"
        )

    assert result["action"] == "skipped_safety"
    assert result["reason"] == "rate_limit_24h"
    fake_sl.reply_to_thread.assert_not_called()


@pytest.mark.asyncio
async def test_skips_after_two_total_replies(positive_classification: Classification) -> None:
    lead_id = 1002
    # Two prior sends both older than 24h, so rate-limit doesn't trigger
    _seed_prior_send(lead_id, hours_ago=72, suffix="_a")
    _seed_prior_send(lead_id, hours_ago=48, suffix="_b")

    from outbound.replies import handler as handler_mod

    fake_sl_cm = AsyncMock()
    fake_sl = AsyncMock()
    fake_sl.get_message_history = AsyncMock(return_value=[{"type": "REPLY", "email_body": "ok"}])
    fake_sl.update_lead_category = AsyncMock(return_value={"ok": True})
    fake_sl.reply_to_thread = AsyncMock()
    fake_sl_cm.__aenter__ = AsyncMock(return_value=fake_sl)
    fake_sl_cm.__aexit__ = AsyncMock(return_value=None)

    with (
        patch.object(handler_mod, "SmartleadClient", return_value=fake_sl_cm),
        patch.object(handler_mod, "classify_reply", return_value=positive_classification),
        patch.object(handler_mod, "draft_reply", return_value=None),
    ):
        result = await handler_mod.handle_reply(
            campaign_id=99, lead_id=lead_id, message_id="msg_third"
        )

    assert result["action"] == "skipped_safety"
    assert result["reason"] == "max_thread_replies"


@pytest.mark.asyncio
async def test_drops_not_interested_without_reply() -> None:
    from outbound.replies import handler as handler_mod

    fake_sl_cm = AsyncMock()
    fake_sl = AsyncMock()
    fake_sl.get_message_history = AsyncMock(return_value=[{"type": "REPLY", "email_body": "no thanks"}])
    fake_sl.update_lead_category = AsyncMock(return_value={"ok": True})
    fake_sl.reply_to_thread = AsyncMock()
    fake_sl_cm.__aenter__ = AsyncMock(return_value=fake_sl)
    fake_sl_cm.__aexit__ = AsyncMock(return_value=None)

    classification = Classification(
        category="not_interested",
        confidence=0.99,
        reasoning="Clean polite no.",
    )

    with (
        patch.object(handler_mod, "SmartleadClient", return_value=fake_sl_cm),
        patch.object(handler_mod, "classify_reply", return_value=classification),
    ):
        result = await handler_mod.handle_reply(
            campaign_id=99, lead_id=2001, message_id="msg_no"
        )

    assert result["action"] == "labeled_dropped"
    fake_sl.reply_to_thread.assert_not_called()
    fake_sl.update_lead_category.assert_awaited_once()


@pytest.mark.asyncio
async def test_referral_always_escalates() -> None:
    from outbound.replies import handler as handler_mod

    fake_sl_cm = AsyncMock()
    fake_sl = AsyncMock()
    fake_sl.get_message_history = AsyncMock(return_value=[{"type": "REPLY", "email_body": "ask sarah@acme.com"}])
    fake_sl.update_lead_category = AsyncMock(return_value={"ok": True})
    fake_sl.reply_to_thread = AsyncMock()
    fake_sl_cm.__aenter__ = AsyncMock(return_value=fake_sl)
    fake_sl_cm.__aexit__ = AsyncMock(return_value=None)

    classification = Classification(
        category="referral",
        confidence=0.99,
        reasoning="Points to colleague.",
    )

    with (
        patch.object(handler_mod, "SmartleadClient", return_value=fake_sl_cm),
        patch.object(handler_mod, "classify_reply", return_value=classification),
    ):
        result = await handler_mod.handle_reply(
            campaign_id=99, lead_id=3001, message_id="msg_ref"
        )

    assert result["action"] == "escalated"
    fake_sl.reply_to_thread.assert_not_called()


@pytest.mark.asyncio
async def test_idempotency_skips_known_message() -> None:
    from outbound.replies import handler as handler_mod
    lead_id = 4001
    _seed_prior_send(lead_id, hours_ago=1)

    # Use the same message_id that was already recorded
    fake_sl_cm = AsyncMock()
    fake_sl_cm.__aenter__ = AsyncMock()
    fake_sl_cm.__aexit__ = AsyncMock()
    with patch.object(handler_mod, "SmartleadClient", return_value=fake_sl_cm):
        result = await handler_mod.handle_reply(
            campaign_id=99, lead_id=lead_id, message_id=f"msg_prior_{lead_id}"
        )
    assert result["action"] == "noop_idempotent"
    # Smartlead client should NOT have been entered
    fake_sl_cm.__aenter__.assert_not_called()
