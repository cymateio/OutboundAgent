from __future__ import annotations

import json

from outbound.brief.loader import get_active_brief, upsert_brief_revision
from outbound.db import connect


def seed_icps_from_brief() -> dict:
    """Insert any segments from the active brief that aren't already in the DB.

    Existing ICPs (matched by name) are left untouched — the brief is the seed,
    not the source of truth for already-committed campaigns.
    """
    brief = get_active_brief()
    brief_rev_id = upsert_brief_revision(brief)

    new_count = 0
    skipped_count = 0
    with connect() as conn:
        for seg in brief.icp_segments.segments:
            existing = conn.execute(
                "SELECT id FROM icps WHERE name = ?", (seg.label,)
            ).fetchone()
            if existing:
                skipped_count += 1
                continue
            conn.execute(
                "INSERT INTO icps (name, segment, filters_json, pain_hook, brief_rev_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    seg.label,
                    seg.name,
                    json.dumps(seg.filters),
                    seg.pain_hook,
                    brief_rev_id,
                ),
            )
            new_count += 1
    return {"new": new_count, "skipped": skipped_count}


def list_icps() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, name, segment, filters_json, pain_hook, created_at FROM icps ORDER BY id"
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["filters"] = json.loads(d.pop("filters_json") or "{}")
        out.append(d)
    return out


def create_icp(name: str, segment: str, filters: dict, pain_hook: str = "") -> int:
    """Manually create an ICP not from the brief."""
    brief_rev_id = upsert_brief_revision(get_active_brief())
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO icps (name, segment, filters_json, pain_hook, brief_rev_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (name, segment, json.dumps(filters), pain_hook, brief_rev_id),
        )
        return int(cur.lastrowid)
