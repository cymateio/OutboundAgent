from __future__ import annotations

from typing import Literal

from anthropic import Anthropic
from pydantic import BaseModel, Field

from outbound.config import get_settings
from outbound.craft.prompts import classifier_system_blocks, task_block

Category = Literal[
    "positive",
    "objection",
    "question",
    "referral",
    "not_interested",
    "ooo",
    "spam",
    "unclear",
]


class Classification(BaseModel):
    category: Category
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    mentioned_objection: str | None = None
    mentioned_product_question: str | None = None


CLASSIFY_TOOL = {
    "name": "submit_classification",
    "description": "Submit the classification of a reply to a cold outreach email.",
    "input_schema": {
        "type": "object",
        "properties": {
            "category": {
                "type": "string",
                "enum": [
                    "positive",
                    "objection",
                    "question",
                    "referral",
                    "not_interested",
                    "ooo",
                    "spam",
                    "unclear",
                ],
            },
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "reasoning": {"type": "string"},
            "mentioned_objection": {"type": ["string", "null"]},
            "mentioned_product_question": {"type": ["string", "null"]},
        },
        "required": ["category", "confidence", "reasoning"],
    },
}


def _format_thread(messages: list[dict]) -> str:
    """Render a Smartlead message-history into a readable thread."""
    lines: list[str] = []
    for m in messages:
        mtype = m.get("type", "?").upper()
        when = m.get("time", "")
        subject = m.get("subject", "")
        body = (m.get("email_body") or "").strip()
        lines.append(f"--- {mtype} @ {when} ---")
        if subject:
            lines.append(f"Subject: {subject}")
        lines.append(body)
        lines.append("")
    return "\n".join(lines).strip()


def classify_reply(thread_messages: list[dict]) -> Classification:
    settings = get_settings()
    if not thread_messages:
        return Classification(
            category="unclear",
            confidence=0.0,
            reasoning="No messages to classify",
        )

    thread_text = _format_thread(thread_messages)
    user_message = (
        "Classify the most recent reply in this thread. Consider the full thread for context.\n\n"
        f"<thread>\n{thread_text}\n</thread>\n\n"
        "Return your classification via the submit_classification tool."
    )

    client = Anthropic(api_key=settings.anthropic_api_key)
    response = client.messages.create(
        model=settings.classifier_model,
        max_tokens=600,
        system=classifier_system_blocks() + [task_block("Be conservative — when uncertain, return `unclear`.")],
        tools=[CLASSIFY_TOOL],
        tool_choice={"type": "tool", "name": "submit_classification"},
        messages=[{"role": "user", "content": user_message}],
    )

    tool_use = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
    if tool_use is None:
        return Classification(
            category="unclear",
            confidence=0.0,
            reasoning="Model did not return tool_use",
        )

    return Classification.model_validate(tool_use.input)
