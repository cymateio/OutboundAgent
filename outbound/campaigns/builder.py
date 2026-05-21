from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from outbound.config import get_settings
from outbound.copy.writer import SequenceDraft, generate_sequence, get_latest_sequence
from outbound.data.csv_source import leads_for_icp
from outbound.db import connect
from outbound.smartlead.client import SmartleadClient
from outbound.smartlead.models import LeadPayload, SequenceStep

log = logging.getLogger(__name__)


def _sequence_to_smartlead(draft: SequenceDraft) -> list[dict]:
    steps = [
        SequenceStep(
            step_number=s.step_number,
            delay_days=s.delay_days,
            subject=s.subject,
            body=s.body,
        )
        for s in draft.steps
    ]
    return [s.to_smartlead() for s in steps]


def _default_schedule() -> dict:
    settings = get_settings()
    return {
        "timezone": settings.sender_timezone,
        "days_of_the_week": [1, 2, 3, 4, 5],  # Mon-Fri
        "start_hour": f"{settings.sender_from_hour:02d}:00",
        "end_hour": f"{settings.sender_to_hour:02d}:00",
        "min_time_btw_emails": 10,
        "max_new_leads_per_day": settings.max_emails_per_day_per_inbox,
    }


async def launch_campaign(
    *,
    icp_id: int,
    inbox_ids: list[int],
    campaign_name: str | None = None,
    regenerate_copy: bool = False,
    start: bool = True,
) -> dict:
    """End-to-end campaign launch.

    inbox_ids are LOCAL inbox IDs (not Smartlead account IDs) — we resolve.
    """
    if not inbox_ids:
        raise ValueError("At least one inbox must be assigned to the campaign")

    with connect() as conn:
        icp = conn.execute(
            "SELECT id, name FROM icps WHERE id = ?", (icp_id,)
        ).fetchone()
        if not icp:
            raise ValueError(f"ICP id {icp_id} not found")

        placeholders = ",".join("?" * len(inbox_ids))
        rows = conn.execute(
            f"SELECT smartlead_email_account_id FROM inboxes WHERE id IN ({placeholders})",
            tuple(inbox_ids),
        ).fetchall()
    sl_account_ids = [int(r["smartlead_email_account_id"]) for r in rows]
    if len(sl_account_ids) != len(inbox_ids):
        raise ValueError("Some inbox ids did not resolve to a Smartlead account")

    # 1) Sequence
    draft = None if regenerate_copy else get_latest_sequence(icp_id)
    if draft is None:
        log.info("Generating new sequence for ICP %s", icp_id)
        draft = generate_sequence(icp_id)

    # 2) Leads
    raw_leads = leads_for_icp(icp_id)
    if not raw_leads:
        raise ValueError(
            f"No leads imported for ICP {icp_id}. Run `outbound leads import` first."
        )
    payloads = [
        LeadPayload(
            email=row["email"],
            first_name=row.get("first_name"),
            last_name=row.get("last_name"),
            company_name=row.get("company"),
            custom_fields=(json.loads(row["custom_json"]) if row.get("custom_json") else {}),
        ).model_dump(exclude_none=True)
        for row in raw_leads
    ]

    name = campaign_name or f"{icp['name']} — {datetime.now(timezone.utc):%Y-%m-%d}"

    async with SmartleadClient() as sl:
        # 3) Create campaign
        created = await sl.create_campaign(name=name)
        sl_campaign_id = int(created.get("id") or created.get("campaign_id"))
        log.info("Created Smartlead campaign %s (%s)", sl_campaign_id, name)

        # 4) Sequence
        await sl.set_campaign_sequence(sl_campaign_id, _sequence_to_smartlead(draft))

        # 5) Inboxes
        await sl.assign_inboxes(sl_campaign_id, sl_account_ids)

        # 6) Leads
        added = await sl.add_leads(sl_campaign_id, payloads)

        # 7) Schedule
        await sl.schedule_campaign(sl_campaign_id, _default_schedule())

        # 8) Optional: start
        if start:
            await sl.set_campaign_status(sl_campaign_id, "START")

    final_status = "running" if start else "draft"

    # 9) Mirror local
    with connect() as conn:
        seq_row = conn.execute(
            "SELECT id FROM sequences WHERE icp_id = ? ORDER BY id DESC LIMIT 1",
            (icp_id,),
        ).fetchone()
        seq_id = int(seq_row["id"]) if seq_row else None
        conn.execute(
            "INSERT INTO campaigns (smartlead_campaign_id, icp_id, sequence_id, status) "
            "VALUES (?, ?, ?, ?)",
            (sl_campaign_id, icp_id, seq_id, final_status),
        )

    return {
        "smartlead_campaign_id": sl_campaign_id,
        "name": name,
        "status": final_status,
        "leads_uploaded": added.get("total_uploaded", len(payloads)),
        "inboxes": sl_account_ids,
        "sequence_steps": [s.model_dump() for s in draft.steps],
        "smartlead_url": f"https://app.smartlead.ai/app/email-campaigns/{sl_campaign_id}",
    }
