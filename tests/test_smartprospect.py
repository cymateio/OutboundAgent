from __future__ import annotations

from unittest.mock import patch

import pytest

from outbound.data.base import ICPCriteria
from outbound.data.smartprospect import build_search_body, find_leads


def _icp() -> ICPCriteria:
    return ICPCriteria(
        name="lead_gen_agency",
        segment="agency",
        filters={
            "titles": ["Founder", "CEO"],
            "industries": ["Marketing & Advertising"],
            "geos": ["United States"],
            "keywords": ["cold email"],
            "headcount_buckets": ["11-50"],
            "smartprospect": {"titleExactMatch": True},
        },
        pain_hook="…",
    )


def test_build_search_body_maps_known_keys() -> None:
    body = build_search_body(_icp())
    assert body["title"] == ["Founder", "CEO"]
    assert body["companyIndustry"] == ["Marketing & Advertising"]
    assert body["country"] == ["United States"]
    assert body["companyKeyword"] == ["cold email"]
    assert body["companyHeadCount"] == ["11-50"]
    assert body["titleExactMatch"] is True


def test_build_search_body_empty_when_no_filters() -> None:
    icp = ICPCriteria(name="x", segment="x", filters={})
    assert build_search_body(icp) == {}


def _row(
    *,
    email: str | None,
    first: str = "Jane",
    last: str = "Doe",
    company: str = "Acme",
    website: str = "https://acme.com",
    contact_id: str = "abc",
) -> dict:
    return {
        "id": contact_id,
        "firstName": first,
        "lastName": last,
        "fullName": f"{first} {last}",
        "title": "Founder",
        "company": {"name": company, "website": website},
        "email": email or "",
        "linkedin": "linkedin.com/in/jdoe",
        "country": "United States",
    }


def test_find_leads_paginates_via_scroll_id_and_dedupes() -> None:
    calls: list[dict] = []

    async def fake_request(self, method, path, *, params=None, json=None, base_url=None):
        calls.append({"path": path, "json": json, "base_url": base_url})
        if path == "/search-email-leads/search-contacts":
            if not json.get("scroll_id"):
                return {
                    "success": True,
                    "data": {
                        "list": [
                            _row(email="a@acme.com", contact_id="1"),
                            _row(email="b@beta.com", contact_id="2", first="Bob"),
                        ],
                        "scroll_id": "page2",
                        "total_count": 3,
                    },
                }
            assert json["scroll_id"] == "page2"
            return {
                "success": True,
                "data": {
                    "list": [
                        _row(email="a@acme.com", contact_id="1"),  # duplicate
                        _row(email="c@gamma.com", contact_id="3", first="Carol"),
                    ],
                    "scroll_id": None,
                    "total_count": 3,
                },
            }
        raise AssertionError(f"unexpected path: {path}")

    with patch("outbound.smartlead.client.SmartleadClient._request", new=fake_request):
        leads, notes = find_leads(_icp(), max_leads=10, enrich_missing_emails=False)

    assert [ld.email for ld in leads] == ["a@acme.com", "b@beta.com", "c@gamma.com"]
    assert "SmartProspect" in notes
    assert len(calls) == 2
    assert calls[0]["base_url"].endswith("prospect-api.smartlead.ai/api/v1")


def test_find_leads_enriches_missing_emails_via_find_emails() -> None:
    async def fake_request(self, method, path, *, params=None, json=None, base_url=None):
        if path == "/search-email-leads/search-contacts":
            return {
                "success": True,
                "data": {
                    "list": [
                        _row(email=None, first="Eve", last="Adams", website="https://eveco.com", contact_id="7"),
                        _row(email="solid@known.com", contact_id="8"),
                    ],
                    "scroll_id": None,
                },
            }
        if path == "/search-email-leads/search-contacts/find-emails":
            assert json["contacts"][0] == {
                "firstName": "Eve",
                "lastName": "Adams",
                "companyDomain": "eveco.com",
            }
            return {
                "success": True,
                "data": [
                    {
                        "firstName": "Eve",
                        "lastName": "Adams",
                        "companyDomain": "eveco.com",
                        "email_id": "eve@eveco.com",
                        "status": "Found",
                        "verification_status": "Valid",
                    }
                ],
            }
        raise AssertionError(f"unexpected path: {path}")

    with patch("outbound.smartlead.client.SmartleadClient._request", new=fake_request):
        leads, _ = find_leads(_icp(), max_leads=10, enrich_missing_emails=True)

    emails = sorted(ld.email for ld in leads)
    assert emails == ["eve@eveco.com", "solid@known.com"]


def test_find_leads_stops_at_max() -> None:
    async def fake_request(self, method, path, *, params=None, json=None, base_url=None):
        # Return a big page; we should cap before consuming all.
        return {
            "success": True,
            "data": {
                "list": [_row(email=f"u{i}@acme.com", contact_id=str(i)) for i in range(50)],
                "scroll_id": "more",
            },
        }

    with patch("outbound.smartlead.client.SmartleadClient._request", new=fake_request):
        leads, _ = find_leads(_icp(), max_leads=5, enrich_missing_emails=False)

    assert len(leads) == 5


def test_find_leads_refuses_empty_body() -> None:
    icp = ICPCriteria(name="x", segment="x", filters={})

    async def fake_request(self, *a, **kw):  # noqa: ANN001, ANN002, ANN003
        raise AssertionError("client should not be called when body is empty")

    with patch("outbound.smartlead.client.SmartleadClient._request", new=fake_request):
        leads, notes = find_leads(icp, max_leads=10)

    assert leads == []
    assert "empty body" in notes
