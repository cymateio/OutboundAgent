from outbound.db import connect
from outbound.icp.from_brief import list_icps, seed_icps_from_brief


def test_seeds_segments_from_brief() -> None:
    result = seed_icps_from_brief()
    assert result["new"] >= 3
    rows = list_icps()
    names = {r["name"] for r in rows}
    assert "Lead-gen agency" in names


def test_idempotent_seed() -> None:
    first = seed_icps_from_brief()
    second = seed_icps_from_brief()
    assert second["new"] == 0
    assert second["skipped"] == first["new"]


def test_pain_hooks_persisted() -> None:
    seed_icps_from_brief()
    rows = list_icps()
    hooks = [r["pain_hook"] for r in rows]
    assert all(hooks), "every seeded ICP should carry the pain hook from the brief"
    assert any("inbox" in (h or "").lower() for h in hooks)
