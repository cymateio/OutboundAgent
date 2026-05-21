from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from outbound.infra.smart_senders import _build_domains_payload, place_order


def test_build_domains_payload_groups_mailboxes_per_domain() -> None:
    payload = _build_domains_payload(
        {
            "newdomain.com": ["a@newdomain.com", "b@newdomain.com"],
            "other.io": ["c@other.io"],
        }
    )
    by_domain = {d["domain_name"]: d["mailboxes"] for d in payload}
    assert by_domain["newdomain.com"] == ["a@newdomain.com", "b@newdomain.com"]
    assert by_domain["other.io"] == ["c@other.io"]


def test_build_domains_payload_rejects_empty_mailbox_list() -> None:
    with pytest.raises(ValueError, match="no valid mailbox"):
        _build_domains_payload({"newdomain.com": []})


def test_place_order_sends_expected_payload_and_syncs() -> None:
    captured: dict = {}

    async def fake_request(self, method, path, *, params=None, json=None, base_url=None):
        captured["method"] = method
        captured["path"] = path
        captured["json"] = json
        captured["base_url"] = base_url
        return {"ok": True, "data": []}

    async def fake_sync() -> dict:
        captured["synced"] = True
        return {"new": 2, "updated": 0}

    with patch("outbound.smartlead.client.SmartleadClient._request", new=fake_request), patch(
        "outbound.infra.smart_senders.sync_inboxes", new=fake_sync
    ):
        result = asyncio.run(
            place_order(
                vendor_id=1,
                domain_mailboxes={"newdomain.com": ["a@newdomain.com", "b@newdomain.com"]},
                forwarding_domain="smartlead.ai",
                user_name="Wes",
            )
        )

    assert captured["method"] == "POST"
    assert captured["path"] == "/smart-senders/place-order"
    assert captured["base_url"].endswith("smart-senders.smartlead.ai/api/v1")
    assert captured["json"] == {
        "vendor_id": 1,
        "domains": [
            {
                "domain_name": "newdomain.com",
                "mailboxes": ["a@newdomain.com", "b@newdomain.com"],
            }
        ],
        "forwarding_domain": "smartlead.ai",
        "user_details": {"name": "Wes"},
    }
    assert captured.get("synced") is True
    assert result["order"] == {"ok": True, "data": []}
    assert result["sync"] == {"new": 2, "updated": 0}


def test_place_order_skips_sync_when_disabled() -> None:
    async def fake_request(self, *a, **kw):  # noqa: ANN001, ANN002, ANN003
        return {"ok": True}

    sync_called = {"v": False}

    async def fake_sync() -> dict:
        sync_called["v"] = True
        return {}

    with patch("outbound.smartlead.client.SmartleadClient._request", new=fake_request), patch(
        "outbound.infra.smart_senders.sync_inboxes", new=fake_sync
    ):
        asyncio.run(
            place_order(
                vendor_id=1,
                domain_mailboxes={"d.com": ["x@d.com"]},
                forwarding_domain="smartlead.ai",
                sync_after=False,
            )
        )

    assert sync_called["v"] is False
