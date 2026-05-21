"""SmartSenders provisioning — order new domains + mailboxes via Smartlead.

Wraps `POST /smart-senders/place-order` on smart-senders.smartlead.ai. After a
successful order we re-sync the inbox registry so the new accounts show up in
the local DB and become eligible for campaign assignment.
"""

from __future__ import annotations

import logging
from typing import Iterable

from outbound.infra.inbox_registry import sync_inboxes
from outbound.smartlead.client import SmartleadClient

log = logging.getLogger(__name__)


def _build_domains_payload(
    domain_mailboxes: dict[str, Iterable[str]],
) -> list[dict]:
    out: list[dict] = []
    for domain, mailboxes in domain_mailboxes.items():
        clean = [m.strip() for m in mailboxes if m and "@" in m]
        if not clean:
            raise ValueError(f"domain {domain!r} has no valid mailbox addresses")
        out.append({"domain_name": domain, "mailboxes": clean})
    return out


async def place_order(
    *,
    vendor_id: int,
    domain_mailboxes: dict[str, Iterable[str]],
    forwarding_domain: str,
    user_name: str | None = None,
    sync_after: bool = True,
) -> dict:
    """Place a SmartSenders order and (optionally) refresh the local inbox registry.

    domain_mailboxes: {"newdomain.com": ["a@newdomain.com", "b@newdomain.com"], ...}
    """
    domains_payload = _build_domains_payload(domain_mailboxes)
    user_details = {"name": user_name} if user_name else None

    async with SmartleadClient() as sl:
        order_resp = await sl.place_smart_senders_order(
            vendor_id=vendor_id,
            domains=domains_payload,
            forwarding_domain=forwarding_domain,
            user_details=user_details,
        )

    result: dict = {"order": order_resp}
    if sync_after:
        # New mailboxes show up on the account once Smartlead provisions them.
        # The sync may not pick them up immediately if provisioning is async on
        # their side, but it's the right next step from our side regardless.
        try:
            result["sync"] = await sync_inboxes()
        except Exception as e:  # noqa: BLE001
            log.warning("inbox sync after place-order failed: %s", e)
            result["sync_error"] = str(e)
    return result
