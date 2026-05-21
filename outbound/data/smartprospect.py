"""Smartlead SmartProspect lead source.

Wraps the `/search-email-leads/search-contacts` and `.../find-emails` endpoints
on `prospect-api.smartlead.ai`. Implements the same Lead-yielding contract as
the CSV and AI Ark sources so the CLI / campaign builder stay swappable.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from outbound.data.base import ICPCriteria, Lead
from outbound.smartlead.client import SmartleadClient

log = logging.getLogger(__name__)


# Map our generic ICPCriteria.filters keys to SmartProspect body keys.
# Any unknown key under filters["smartprospect"] (a dict) is passed through
# verbatim — that's the escape hatch for advanced filters.
_FILTER_MAP = {
    "titles": "title",
    "industries": "companyIndustry",
    "geos": "country",
    "keywords": "companyKeyword",
    "company_domains": "companyDomain",
    "departments": "department",
    "levels": "level",
    "cities": "city",
    "states": "state",
}


def build_search_body(icp: ICPCriteria) -> dict[str, Any]:
    body: dict[str, Any] = {}
    src = icp.filters or {}
    for our_key, their_key in _FILTER_MAP.items():
        val = src.get(our_key)
        if val:
            body[their_key] = list(val) if not isinstance(val, list) else val
    # Headcount range — only emit if the ICP specifies SmartProspect-compatible
    # bucket strings (e.g. ["11-50", "51-200"]) under `headcount_buckets`. The
    # raw headcount_min/_max ints don't translate cleanly without knowing the
    # vendor's bucket vocabulary, so we don't guess.
    buckets = src.get("headcount_buckets")
    if buckets:
        body["companyHeadCount"] = list(buckets)
    # Escape hatch: pass-through for advanced filters.
    extra = src.get("smartprospect") or {}
    if isinstance(extra, dict):
        body.update(extra)
    return body


async def _search_async(
    icp: ICPCriteria,
    *,
    max_leads: int,
    enrich_missing_emails: bool,
) -> tuple[list[Lead], str]:
    body = build_search_body(icp)
    if not body:
        return [], "No filters resolved from ICP — refusing to call SmartProspect with empty body."

    leads: list[Lead] = []
    seen_emails: set[str] = set()
    needs_email: list[dict] = []
    scroll_id: str | None = None
    pages = 0
    page_size = min(max_leads, 500)

    async with SmartleadClient() as sl:
        while len(leads) + len(needs_email) < max_leads:
            resp = await sl.search_contacts(
                filters=body, limit=page_size, scroll_id=scroll_id
            )
            data = (resp or {}).get("data") or {}
            rows = data.get("list") or []
            pages += 1
            if not rows:
                break

            for row in rows:
                lead = _row_to_lead(row)
                if lead.email:
                    if lead.email in seen_emails:
                        continue
                    seen_emails.add(lead.email)
                    leads.append(lead)
                    if len(leads) >= max_leads:
                        break
                elif enrich_missing_emails:
                    domain = ((row.get("company") or {}).get("website") or "").strip()
                    domain = _normalize_domain(domain)
                    if domain and row.get("firstName") and row.get("lastName"):
                        needs_email.append(
                            {
                                "firstName": row["firstName"],
                                "lastName": row["lastName"],
                                "companyDomain": domain,
                                "_row": row,
                            }
                        )

            scroll_id = data.get("scroll_id")
            if not scroll_id or len(leads) >= max_leads:
                break

        # Enrich rows that lacked an email (batches of 10).
        for batch_start in range(0, len(needs_email), 10):
            if len(leads) >= max_leads:
                break
            batch = needs_email[batch_start : batch_start + 10]
            payload = [
                {k: v for k, v in c.items() if k != "_row"} for c in batch
            ]
            resp = await sl.find_emails(payload)
            found = (resp or {}).get("data") or []
            for original, found_entry in zip(batch, found):
                email = (found_entry.get("email_id") or "").strip()
                if not email or found_entry.get("status") != "Found":
                    continue
                if email in seen_emails:
                    continue
                seen_emails.add(email)
                row = original["_row"]
                lead = _row_to_lead(row, email_override=email)
                leads.append(lead)
                if len(leads) >= max_leads:
                    break

    notes = f"SmartProspect: {pages} page(s), {len(leads)} verified leads."
    return leads, notes


def _normalize_domain(url_or_domain: str) -> str:
    s = url_or_domain.strip().lower()
    for prefix in ("https://", "http://"):
        if s.startswith(prefix):
            s = s[len(prefix) :]
    if s.startswith("www."):
        s = s[4:]
    return s.split("/", 1)[0]


def _row_to_lead(row: dict, *, email_override: str | None = None) -> Lead:
    company_obj = row.get("company") or {}
    email = email_override or (row.get("email") or "").strip()
    custom = {
        "linkedin": row.get("linkedin") or "",
        "city": row.get("city") or "",
        "state": row.get("state") or "",
        "country": row.get("country") or "",
        "industry": row.get("industry") or "",
        "company_website": company_obj.get("website") or "",
        "smartprospect_id": row.get("id") or "",
    }
    custom = {k: v for k, v in custom.items() if v}
    return Lead(
        email=email,
        first_name=row.get("firstName") or None,
        last_name=row.get("lastName") or None,
        company=company_obj.get("name") or None,
        title=row.get("title") or None,
        custom=custom,
    )


def find_leads(
    icp: ICPCriteria,
    *,
    max_leads: int = 25,
    enrich_missing_emails: bool = True,
) -> tuple[list[Lead], str]:
    """Sync wrapper. Returns (leads, notes) — matches the AI Ark contract."""
    return asyncio.run(
        _search_async(
            icp,
            max_leads=max_leads,
            enrich_missing_emails=enrich_missing_emails,
        )
    )
