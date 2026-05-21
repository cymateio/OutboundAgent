from __future__ import annotations

from anthropic import Anthropic
from pydantic import BaseModel

from outbound.config import get_settings
from outbound.craft.prompts import responder_system_blocks, task_block
from outbound.replies.classifier import Classification


class ReplyDraft(BaseModel):
    body: str
    confidence_to_send: float
    reasoning: str


REPLY_TOOL = {
    "name": "submit_reply",
    "description": "Submit a drafted reply to send back to a cold-outreach prospect.",
    "input_schema": {
        "type": "object",
        "properties": {
            "body": {"type": "string"},
            "confidence_to_send": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "description": "How confident you are this reply is safe to auto-send. <0.85 means escalate.",
            },
            "reasoning": {
                "type": "string",
                "description": "One sentence on what angle you took and why.",
            },
        },
        "required": ["body", "confidence_to_send", "reasoning"],
    },
}


def _format_thread(messages: list[dict]) -> str:
    lines: list[str] = []
    for m in messages:
        mtype = m.get("type", "?").upper()
        body = (m.get("email_body") or "").strip()
        lines.append(f"--- {mtype} ---\n{body}\n")
    return "\n".join(lines).strip()


def draft_reply(
    thread_messages: list[dict],
    classification: Classification,
    lead: dict | None = None,
) -> ReplyDraft:
    settings = get_settings()

    lead_context = ""
    if lead:
        lead_context = (
            f"\nLead context: name={lead.get('first_name', '')}, "
            f"company={lead.get('company_name', '')}, "
            f"title={lead.get('title', '')}\n"
        )

    angle = {
        "positive": "Match their energy. Move toward a concrete next step (a 15-min call or a specific deliverable). Don't oversell.",
        "objection": (
            f"They raised an objection. Best-matched objection from the brief: "
            f"{classification.mentioned_objection or '(unknown — work from objections.md)'}. "
            "Use the brief's response style. Stay candid; don't be defensive."
        ),
        "question": (
            f"They asked: {classification.mentioned_product_question or '(see thread)'}. "
            "Answer ONLY from the brief. If the answer isn't in the brief, say you'll find out and follow up — never invent."
        ),
    }.get(classification.category, "Use judgment.")

    user_message = (
        f"Draft a reply to the prospect's most recent message.\n\n"
        f"Classifier said: {classification.category} (confidence {classification.confidence:.2f}).\n"
        f"Reasoning: {classification.reasoning}\n"
        f"Angle to take: {angle}\n"
        f"{lead_context}\n"
        f"<thread>\n{_format_thread(thread_messages)}\n</thread>\n\n"
        "Submit your draft via the submit_reply tool. Keep it under 80 words. "
        "If the brief doesn't have the answer, set confidence_to_send below 0.85."
    )

    client = Anthropic(api_key=settings.anthropic_api_key)
    response = client.messages.create(
        model=settings.responder_model,
        max_tokens=800,
        system=responder_system_blocks() + [task_block("Be candid. Match the brief's voice exactly.")],
        tools=[REPLY_TOOL],
        tool_choice={"type": "tool", "name": "submit_reply"},
        messages=[{"role": "user", "content": user_message}],
    )

    tool_use = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
    if tool_use is None:
        raise RuntimeError("Responder did not return tool_use")

    return ReplyDraft.model_validate(tool_use.input)
