"""One-off: manually push a reply through the handler for a given (campaign_id, email).

Use when the webhook didn't fire (e.g. machine was stopped). Looks up the lead
by email, then invokes handle_reply() with the resolved IDs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from outbound.replies.handler import handle_reply
from outbound.smartlead.client import SmartleadClient


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign", type=int, required=True)
    parser.add_argument("--lead-email", required=True)
    parser.add_argument("--message-id", default="manual-1")
    args = parser.parse_args()

    async with SmartleadClient() as sl:
        offset = 0
        target_id: int | None = None
        while True:
            leads = await sl.list_leads(args.campaign, offset=offset, limit=100)
            if not leads:
                break
            for entry in leads:
                lead = entry.get("lead", entry)
                email = (lead.get("email") or "").lower()
                if email == args.lead_email.lower():
                    target_id = int(lead.get("id"))
                    break
            if target_id or len(leads) < 100:
                break
            offset += 100

    if not target_id:
        print(f"ERROR: lead {args.lead_email} not found in campaign {args.campaign}", file=sys.stderr)
        sys.exit(1)

    print(f"Found lead_id={target_id} for {args.lead_email}; invoking handler...")
    result = await handle_reply(
        campaign_id=args.campaign,
        lead_id=target_id,
        message_id=args.message_id,
    )
    print("Handler result:")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
