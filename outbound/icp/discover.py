from __future__ import annotations

from anthropic import Anthropic
from pydantic import BaseModel, Field

from outbound.config import get_settings
from outbound.craft.prompts import icp_discovery_system_blocks, task_block


class ProposedICP(BaseModel):
    name: str = Field(description="Display name (e.g., 'Series B B2B SaaS SDR teams')")
    segment: str = Field(description="snake_case identifier (e.g., 'series_b_saas_sdr')")
    rationale: str
    filters: dict
    pain_hook: str


class ICPProposals(BaseModel):
    proposals: list[ProposedICP] = Field(min_length=3, max_length=5)


PROPOSE_TOOL = {
    "name": "submit_proposals",
    "description": "Submit 3-5 proposed ICP segments tailored to the product and optional nudge.",
    "input_schema": {
        "type": "object",
        "properties": {
            "proposals": {
                "type": "array",
                "minItems": 3,
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "segment": {"type": "string"},
                        "rationale": {"type": "string"},
                        "filters": {
                            "type": "object",
                            "properties": {
                                "titles": {"type": "array", "items": {"type": "string"}},
                                "industries": {"type": "array", "items": {"type": "string"}},
                                "headcount_min": {"type": "integer"},
                                "headcount_max": {"type": "integer"},
                                "geos": {"type": "array", "items": {"type": "string"}},
                                "keywords": {"type": "array", "items": {"type": "string"}},
                            },
                            "additionalProperties": True,
                        },
                        "pain_hook": {"type": "string"},
                    },
                    "required": ["name", "segment", "rationale", "filters", "pain_hook"],
                },
            }
        },
        "required": ["proposals"],
    },
}


def discover_icps(nudge: str | None = None) -> ICPProposals:
    settings = get_settings()
    user_message = (
        "Propose 3-5 ICP segments worth running outbound campaigns for. "
        "Each segment must be distinct (different titles or industries or stages). "
        "Avoid duplicating segments already in the brief.\n\n"
        f"Optional nudge from operator: {nudge or '(none)'}\n\n"
        "Submit via the submit_proposals tool. For each proposal: a one-sentence rationale, "
        "structured filters that a lead provider can search on, and a pain_hook in the brief's voice."
    )

    client = Anthropic(api_key=settings.anthropic_api_key)
    response = client.messages.create(
        model=settings.copy_model,
        max_tokens=2000,
        system=icp_discovery_system_blocks() + [task_block("Prioritize segments with sharp, well-defined filters.")],
        tools=[PROPOSE_TOOL],
        tool_choice={"type": "tool", "name": "submit_proposals"},
        messages=[{"role": "user", "content": user_message}],
    )

    tool_use = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
    if tool_use is None:
        raise RuntimeError("ICP discovery did not return tool_use")

    return ICPProposals.model_validate(tool_use.input)
