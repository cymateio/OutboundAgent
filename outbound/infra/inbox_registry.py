from __future__ import annotations

import logging

from outbound.db import connect
from outbound.smartlead.client import SmartleadClient

log = logging.getLogger(__name__)


def _domain_of(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    return email.rsplit("@", 1)[-1].lower()


async def sync_inboxes() -> dict:
    """Pull all email accounts from Smartlead and upsert into local inboxes table."""
    new_count = 0
    updated_count = 0
    async with SmartleadClient() as sl:
        offset = 0
        while True:
            page = await sl.list_email_accounts(offset=offset, limit=100)
            if not page:
                break
            for acct in page:
                acct_id = acct.get("id")
                email = acct.get("from_email") or acct.get("email")
                if acct_id is None:
                    continue
                warmup_enabled = bool(
                    (acct.get("warmup_details") or {}).get("status") == "ACTIVE"
                    or acct.get("warmup_enabled")
                )
                status = "active"
                if acct.get("is_smtp_success") is False or acct.get("is_imap_success") is False:
                    status = "broken"

                with connect() as conn:
                    existing = conn.execute(
                        "SELECT id FROM inboxes WHERE smartlead_email_account_id = ?",
                        (acct_id,),
                    ).fetchone()
                    if existing:
                        conn.execute(
                            "UPDATE inboxes SET email=?, domain=?, warmup_enabled=?, status=? "
                            "WHERE smartlead_email_account_id=?",
                            (email, _domain_of(email), int(warmup_enabled), status, acct_id),
                        )
                        updated_count += 1
                    else:
                        conn.execute(
                            "INSERT INTO inboxes (smartlead_email_account_id, email, domain, warmup_enabled, status) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (acct_id, email, _domain_of(email), int(warmup_enabled), status),
                        )
                        new_count += 1
            if len(page) < 100:
                break
            offset += 100
    return {"new": new_count, "updated": updated_count}


def list_local_inboxes() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, smartlead_email_account_id, email, domain, warmup_enabled, status, created_at FROM inboxes ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]
