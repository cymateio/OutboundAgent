from __future__ import annotations

import json
import sqlite3
from typing import Iterable

from anthropic import Anthropic
from pydantic import BaseModel, Field

from outbound.brief.loader import get_active_brief, upsert_brief_revision
from outbound.config import get_settings
from outbound.craft.prompts import copy_system_blocks, task_block
from outbound.db import connect


class SequenceStepDraft(BaseModel):
    step_number: int
    delay_days: int
    subject: str
    body: str


class SequenceDraft(BaseModel):
    icp_name: str
    steps: list[SequenceStepDraft] = Field(min_length=3, max_length=3)


SEQUENCE_TOOL = {
    "name": "submit_sequence",
    "description": "Submit a 3-step cold-email sequence for the given ICP segment.",
    "input_schema": {
        "type": "object",
        "properties": {
            "icp_name": {"type": "string"},
            "steps": {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "step_number": {"type": "integer", "enum": [1, 2, 3]},
                        "delay_days": {"type": "integer", "minimum": 0, "maximum": 30},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["step_number", "delay_days", "subject", "body"],
                },
            },
        },
        "required": ["icp_name", "steps"],
    },
}


def _build_user_message(segment: dict) -> str:
    return (
        "Generate a 3-step cold-email sequence for the following ICP segment. "
        "Use the brief's voice file verbatim — match the tone and style. "
        "Use Smartlead's native merge tokens: {{first_name}}, {{last_name}}, "
        "{{company_name}}. Do NOT use {{company}} — Smartlead won't render it.\n\n"
        f"Segment: {segment.get('label', segment['name'])}\n"
        f"Description: {segment.get('description', '')}\n"
        f"Pain hook: {segment.get('pain_hook', '(none provided)')}\n"
        f"Filters: {json.dumps(segment.get('filters', {}))}\n\n"
        "Step 1 has delay_days=0. Step 2 has delay_days=3 (sent 3 days after step 1). "
        "Step 3 has delay_days=4 (sent 4 days after step 2). "
        "Submit via the submit_sequence tool."
    )


def generate_sequence(icp_id: int) -> SequenceDraft:
    settings = get_settings()
    brief = get_active_brief()

    with connect() as conn:
        row = conn.execute(
            "SELECT name, segment, filters_json, pain_hook FROM icps WHERE id = ?",
            (icp_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"ICP id {icp_id} not found")

    segment_payload = {
        "name": row["segment"],
        "label": row["name"],
        "description": "",
        "pain_hook": row["pain_hook"] or "",
        "filters": json.loads(row["filters_json"] or "{}"),
    }
    for seg in brief.icp_segments.segments:
        if seg.name == row["segment"]:
            segment_payload["description"] = seg.description
            if not segment_payload["pain_hook"]:
                segment_payload["pain_hook"] = seg.pain_hook
            break

    client = Anthropic(api_key=settings.anthropic_api_key)
    response = client.messages.create(
        model=settings.copy_model,
        max_tokens=2000,
        system=copy_system_blocks() + [task_block("Output the sequence by calling submit_sequence.")],
        tools=[SEQUENCE_TOOL],
        tool_choice={"type": "tool", "name": "submit_sequence"},
        messages=[{"role": "user", "content": _build_user_message(segment_payload)}],
    )

    tool_use = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
    if tool_use is None:
        raise RuntimeError("Model did not produce a tool_use response")

    draft = SequenceDraft.model_validate(tool_use.input)
    _validate_sequence(draft)
    _persist_sequence(icp_id, draft, brief.dir_hash)
    return draft


def _validate_sequence(draft: SequenceDraft) -> None:
    delays_expected = {1: 0, 2: 3, 3: 4}
    seen = set()
    for step in draft.steps:
        if step.step_number in seen:
            raise ValueError(f"Duplicate step_number {step.step_number}")
        seen.add(step.step_number)
        if step.delay_days != delays_expected[step.step_number]:
            raise ValueError(
                f"Step {step.step_number} should have delay_days={delays_expected[step.step_number]}, got {step.delay_days}"
            )
        word_count = len(step.body.split())
        if word_count > 130:
            raise ValueError(f"Step {step.step_number} too long: {word_count} words (max 130)")


def _persist_sequence(icp_id: int, draft: SequenceDraft, dir_hash: str) -> int:
    brief_rev_id = upsert_brief_revision(get_active_brief())
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO sequences (icp_id, brief_rev_id, json_body) VALUES (?, ?, ?)",
            (icp_id, brief_rev_id, draft.model_dump_json()),
        )
        return int(cur.lastrowid)


def get_latest_sequence(icp_id: int) -> SequenceDraft | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT json_body FROM sequences WHERE icp_id = ? ORDER BY id DESC LIMIT 1",
            (icp_id,),
        ).fetchone()
    if not row:
        return None
    return SequenceDraft.model_validate_json(row["json_body"])
