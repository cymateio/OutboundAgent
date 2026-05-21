from __future__ import annotations

import asyncio
from typing import Any

import httpx

from outbound.config import get_settings


class SmartleadError(Exception):
    pass


class SmartleadClient:
    """Async httpx wrapper for the Smartlead REST API.

    Smartlead authenticates via `?api_key=...` on every request.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 30.0,
    ):
        settings = get_settings()
        self.api_key = api_key or settings.smartlead_api_key
        self.base_url = (base_url or settings.smartlead_base_url).rstrip("/")
        self.smartprospect_base_url = settings.smartprospect_base_url.rstrip("/")
        self.smartsenders_base_url = settings.smartsenders_base_url.rstrip("/")
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "SmartleadClient":
        self._client = httpx.AsyncClient(timeout=self._timeout)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Use SmartleadClient as an async context manager")
        return self._client

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any | None = None,
        base_url: str | None = None,
    ) -> Any:
        if not self.api_key:
            raise SmartleadError("SMARTLEAD_API_KEY is not set")

        url = f"{(base_url or self.base_url).rstrip('/')}{path}"
        merged_params = {"api_key": self.api_key, **(params or {})}

        for attempt in range(3):
            try:
                resp = await self.client.request(
                    method, url, params=merged_params, json=json
                )
            except httpx.RequestError as e:
                if attempt == 2:
                    raise SmartleadError(f"network error calling {path}: {e}") from e
                await asyncio.sleep(0.5 * (2 ** attempt))
                continue

            if resp.status_code == 429:
                await asyncio.sleep(1.0 * (2 ** attempt))
                continue
            if resp.status_code >= 500 and attempt < 2:
                await asyncio.sleep(0.5 * (2 ** attempt))
                continue

            if resp.status_code >= 400:
                raise SmartleadError(
                    f"{method} {path} -> {resp.status_code}: {resp.text[:500]}"
                )

            if not resp.content:
                return None
            try:
                return resp.json()
            except ValueError:
                return resp.text
        raise SmartleadError(f"{method} {path} failed after retries")

    # ---- Email accounts ----

    async def list_email_accounts(self, offset: int = 0, limit: int = 100) -> list[dict]:
        data = await self._request(
            "GET", "/email-accounts/", params={"offset": offset, "limit": limit}
        )
        if isinstance(data, dict) and "data" in data:
            return data["data"]
        return data or []

    async def get_email_account(self, account_id: int) -> dict:
        return await self._request("GET", f"/email-accounts/{account_id}")

    async def get_warmup_stats(self, account_id: int) -> dict:
        return await self._request(
            "GET", f"/email-accounts/{account_id}/warmup-stats"
        )

    async def configure_warmup(self, account_id: int, **warmup_options: Any) -> dict:
        return await self._request(
            "POST", f"/email-accounts/{account_id}/warmup", json=warmup_options
        )

    # ---- Campaigns ----

    async def create_campaign(self, name: str, client_id: int | None = None) -> dict:
        payload: dict = {"name": name}
        if client_id is not None:
            payload["client_id"] = client_id
        return await self._request("POST", "/campaigns/create", json=payload)

    async def set_campaign_sequence(self, campaign_id: int, sequences: list[dict]) -> dict:
        return await self._request(
            "POST",
            f"/campaigns/{campaign_id}/sequences",
            json={"sequences": sequences},
        )

    async def assign_inboxes(self, campaign_id: int, email_account_ids: list[int]) -> dict:
        return await self._request(
            "POST",
            f"/campaigns/{campaign_id}/email-accounts",
            json={"email_account_ids": email_account_ids},
        )

    async def add_leads(self, campaign_id: int, leads: list[dict]) -> dict:
        # Smartlead allows up to 400 per call
        results: list[dict] = []
        for i in range(0, len(leads), 400):
            chunk = leads[i : i + 400]
            r = await self._request(
                "POST",
                f"/campaigns/{campaign_id}/leads",
                json={"lead_list": chunk, "settings": {"ignore_global_block_list": False}},
            )
            results.append(r if isinstance(r, dict) else {"raw": r})
        return {"batches": results, "total_uploaded": len(leads)}

    async def schedule_campaign(self, campaign_id: int, schedule: dict) -> dict:
        return await self._request(
            "POST", f"/campaigns/{campaign_id}/schedule", json=schedule
        )

    async def set_campaign_status(self, campaign_id: int, status: str) -> dict:
        return await self._request(
            "POST",
            f"/campaigns/{campaign_id}/status",
            json={"status": status},
        )

    async def get_campaign_analytics(self, campaign_id: int) -> dict:
        return await self._request("GET", f"/campaigns/{campaign_id}/statistics")

    async def list_campaigns(self) -> list[dict]:
        data = await self._request("GET", "/campaigns/")
        if isinstance(data, dict) and "data" in data:
            return data["data"]
        return data or []

    # ---- Replies & lead management ----

    async def get_message_history(self, campaign_id: int, lead_id: int) -> dict:
        return await self._request(
            "GET", f"/campaigns/{campaign_id}/leads/{lead_id}/message-history"
        )

    async def reply_to_thread(
        self,
        campaign_id: int,
        *,
        email_stats_id: str,
        email_body: str,
        reply_message_id: str | None = None,
        reply_email_time: str | None = None,
        reply_email_body: str | None = None,
        cc: str | None = None,
        bcc: str | None = None,
    ) -> dict:
        payload: dict = {
            "email_stats_id": email_stats_id,
            "email_body": email_body,
        }
        if reply_message_id:
            payload["reply_message_id"] = reply_message_id
        if reply_email_time:
            payload["reply_email_time"] = reply_email_time
        if reply_email_body:
            payload["reply_email_body"] = reply_email_body
        if cc:
            payload["cc"] = cc
        if bcc:
            payload["bcc"] = bcc
        return await self._request(
            "POST", f"/campaigns/{campaign_id}/reply-email-thread", json=payload
        )

    async def update_lead_category(
        self,
        campaign_id: int,
        lead_id: int,
        *,
        category: str,
    ) -> dict:
        return await self._request(
            "POST",
            f"/campaigns/{campaign_id}/leads/{lead_id}/category",
            json={"category": category},
        )

    async def list_leads(
        self,
        campaign_id: int,
        offset: int = 0,
        limit: int = 100,
    ) -> list[dict]:
        data = await self._request(
            "GET",
            f"/campaigns/{campaign_id}/leads",
            params={"offset": offset, "limit": limit},
        )
        if isinstance(data, dict) and "data" in data:
            return data["data"]
        return data or []

    # ---- SmartProspect (lead finder) ----

    async def search_contacts(
        self,
        *,
        filters: dict[str, Any],
        limit: int = 100,
        scroll_id: str | None = None,
    ) -> dict:
        body: dict[str, Any] = {"limit": max(1, min(int(limit), 500)), **filters}
        if scroll_id:
            body["scroll_id"] = scroll_id
        return await self._request(
            "POST",
            "/search-email-leads/search-contacts",
            json=body,
            base_url=self.smartprospect_base_url,
        )

    async def find_emails(self, contacts: list[dict]) -> dict:
        if not contacts:
            return {"success": True, "data": []}
        if len(contacts) > 10:
            raise SmartleadError("find_emails accepts at most 10 contacts per call")
        return await self._request(
            "POST",
            "/search-email-leads/search-contacts/find-emails",
            json={"contacts": contacts},
            base_url=self.smartprospect_base_url,
        )

    # ---- SmartSenders (domain + mailbox provisioning) ----

    async def place_smart_senders_order(
        self,
        *,
        vendor_id: int,
        domains: list[dict],
        forwarding_domain: str,
        user_details: dict | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "vendor_id": vendor_id,
            "domains": domains,
            "forwarding_domain": forwarding_domain,
        }
        if user_details:
            payload["user_details"] = user_details
        return await self._request(
            "POST",
            "/smart-senders/place-order",
            json=payload,
            base_url=self.smartsenders_base_url,
        )
