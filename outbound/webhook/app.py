from __future__ import annotations

import logging

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request

from outbound.replies.handler import handle_reply

log = logging.getLogger(__name__)

app = FastAPI(title="Outbound Agent Webhook")


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


REPLY_EVENT_TYPES = {
    "REPLY", "EMAIL_REPLY", "EMAIL_OPEN_REPLY", "LEAD_REPLY",
    "LEAD_REPLY_RECEIVED", "REPLY_RECEIVED",
}


def _pluck(payload: dict, *paths: str):
    """Try a list of dotted paths and return the first truthy value found."""
    for path in paths:
        cur: object = payload
        for part in path.split("."):
            if not isinstance(cur, dict):
                cur = None
                break
            cur = cur.get(part)
            if cur is None:
                break
        if cur:
            return cur
    return None


@app.post("/smartlead/events")
async def smartlead_events(request: Request, background: BackgroundTasks) -> dict:
    """Smartlead webhook receiver.

    Smartlead payloads vary by event type and version. We try several shapes:
    top-level snake_case, top-level camelCase, and nested under
    `campaign.id` / `lead.id` / `data.*`.
    """
    try:
        payload = await request.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"invalid json: {e}")

    log.info("Smartlead webhook payload: %s", payload)

    event_type = str(
        _pluck(payload, "event_type", "event", "type", "data.event_type", "data.event") or ""
    ).upper()

    if event_type and event_type not in REPLY_EVENT_TYPES:
        return {"received": True, "ignored": event_type}

    campaign_id = _pluck(
        payload,
        "campaign_id", "campaignId",
        "campaign.id", "campaign.campaign_id",
        "data.campaign_id", "data.campaignId", "data.campaign.id",
    )
    lead_id = _pluck(
        payload,
        "lead_id", "leadId",
        "lead.id", "lead.lead_id",
        "data.lead_id", "data.leadId", "data.lead.id",
    )
    message_id = _pluck(
        payload,
        "message_id", "messageId",
        "data.message_id", "data.messageId",
        "stats_id", "email_stats_id",
    )

    if not campaign_id or not lead_id:
        log.warning(
            "Webhook missing campaign/lead id. event=%s payload_keys=%s",
            event_type, list(payload.keys()),
        )
        raise HTTPException(status_code=400, detail="missing campaign_id/lead_id")

    background.add_task(
        handle_reply,
        campaign_id=int(campaign_id),
        lead_id=int(lead_id),
        message_id=str(message_id) if message_id else None,
    )
    return {"received": True, "queued": True}
