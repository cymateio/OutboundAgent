"""AI Ark MCP-backed lead source.

The operator provides a natural-language description ("CEOs at lead-gen agencies
in NYC"). We hand it to Claude with AI Ark's MCP server attached. Claude calls
the appropriate AI Ark tools (people_search, email_finder, etc.) to gather
qualifying leads with verified emails, then submits them via the submit_leads
tool we provide.

Architecturally swappable: implements the same Lead-yielding contract as
CSVLeadSource. When Smartlead's SmartProspect API becomes available, the same
CLI command will be re-pointed at that source by changing one import.
"""

from __future__ import annotations

import json
import logging
from typing import Iterable

from anthropic import Anthropic

from outbound.config import get_settings
from outbound.data.base import ICPCriteria, Lead

log = logging.getLogger(__name__)


SUBMIT_LEADS_TOOL = {
    "name": "submit_leads",
    "description": (
        "Submit the final list of qualifying leads found. Call this only after you've "
        "gathered all the leads you intend to return."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "leads": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "email": {"type": "string", "description": "Verified email address"},
                        "first_name": {"type": "string"},
                        "last_name": {"type": "string"},
                        "company": {"type": "string"},
                        "title": {"type": "string"},
                        "linkedin_url": {"type": "string"},
                    },
                    "required": ["email"],
                },
            },
            "notes": {
                "type": "string",
                "description": "Brief notes on the search (filters used, what was skipped, etc.)",
            },
        },
        "required": ["leads"],
    },
}


def _research_prompt(max_leads: int) -> str:
    return (
        "You are an expert B2B lead-sourcing operator with access to AI Ark MCP tools "
        "(people_search, company_search, email_finder, email_finder_results, "
        "industry_search, location_search, etc.).\n\n"
        "Workflow:\n"
        "1. Parse the description into concrete filters (titles, seniority, industries, locations, headcount).\n"
        "2. Use people_search to find candidates. If needed, look up enum values via location_search / industry_search.\n"
        "3. For each promising candidate, use email_finder to find a verified deliverable email. "
        "Poll email_finder_results with the returned trackId until status is complete.\n"
        "4. Skip candidates without a verified deliverable email.\n"
        f"5. Stop after gathering {max_leads} leads with verified emails.\n\n"
        "🚨 CRITICAL FINAL STEP — DO NOT SKIP 🚨\n"
        "After your last tool call, you MUST write a numbered plain-text summary. "
        "Format each lead on its own line(s):\n"
        "  N. <Full Name> | <Title> | <Company> | <verified email> | <LinkedIn URL>\n"
        "Without this summary the operator loses the data. Even if you ran many tool calls, "
        "stop calling tools at the cap and write the final list. The summary is the deliverable.\n"
    )


def _extraction_prompt() -> str:
    return (
        "Extract the leads from the prior research into structured form. "
        "Include ONLY leads where you have a verified deliverable email address. "
        "If the research notes an email is invalid/not-found, skip that lead. "
        "Call the submit_leads tool with the result."
    )


def find_leads(
    description: str,
    *,
    max_leads: int = 25,
    icp: ICPCriteria | None = None,
) -> tuple[list[Lead], str]:
    """Use Claude + AI Ark MCP to find leads, then extract them as structured data.

    Returns (leads, agent_notes). Two-pass:
      Pass 1: MCP-enabled research call, returns text summary.
      Pass 2: Tool-forced extraction call, converts text to Lead records.
    """
    settings = get_settings()
    if not settings.ai_ark_mcp_url:
        raise RuntimeError(
            "AI_ARK_MCP_URL not configured. Add it to .env to use AI Ark lead-finding."
        )

    extra_context = ""
    if icp:
        extra_context = (
            "\nStructured ICP filters (for additional context):\n"
            f"{json.dumps(icp.filters, indent=2)}\n"
            f"Segment label: {icp.name}\n"
        )

    user_message = f"Find leads matching: {description}{extra_context}"
    client = Anthropic(api_key=settings.anthropic_api_key)

    # Pass 1: MCP-enabled research (generous token budget for many tool calls + summary)
    research_kwargs = dict(
        model=settings.copy_model,
        max_tokens=16000,
        mcp_servers=[
            {
                "type": "url",
                "url": settings.ai_ark_mcp_url,
                "name": "ai-ark",
            }
        ],
        system=_research_prompt(max_leads),
        messages=[{"role": "user", "content": user_message}],
        timeout=900.0,
    )
    try:
        research = client.beta.messages.create(
            **research_kwargs,
            betas=["mcp-client-2025-04-04"],
        )
    except TypeError:
        research = client.beta.messages.create(
            **research_kwargs,
            extra_headers={"anthropic-beta": "mcp-client-2025-04-04"},
        )

    research_text = "\n".join(
        getattr(b, "text", "") for b in research.content if getattr(b, "type", None) == "text"
    ).strip()

    mcp_tool_count = sum(1 for b in research.content if getattr(b, "type", None) == "mcp_tool_use")
    log.info(
        "AI Ark research pass: %d MCP tool calls, %d text chars",
        mcp_tool_count,
        len(research_text),
    )

    # Fallback: if the model didn't write a summary, harvest the raw MCP tool_result blocks
    # so Pass 2 still has data to work from. Truncate each result to keep context manageable.
    if len(research_text) < 400:
        chunks: list[str] = [research_text] if research_text else []
        for b in research.content:
            if getattr(b, "type", None) == "mcp_tool_result":
                contents = getattr(b, "content", []) or []
                for c in contents:
                    ctext = getattr(c, "text", "") or ""
                    if ctext:
                        chunks.append(f"--- mcp_tool_result ---\n{ctext[:6000]}")
        if chunks:
            research_text = "\n\n".join(chunks)
            log.info("Augmented research_text with raw MCP results: %d chars", len(research_text))

    if not research_text:
        return [], "Research pass returned no text or tool results — empty response."

    # Pass 2: forced structured extraction
    extraction = client.messages.create(
        model=settings.copy_model,
        max_tokens=4000,
        system=_extraction_prompt(),
        tools=[SUBMIT_LEADS_TOOL],
        tool_choice={"type": "tool", "name": "submit_leads"},
        messages=[
            {"role": "user", "content": f"Original request: {description}"},
            {"role": "assistant", "content": research_text},
            {"role": "user", "content": "Now call submit_leads with the verified-email leads from the above."},
        ],
    )

    leads: list[Lead] = []
    notes = ""
    for block in extraction.content:
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", "") == "submit_leads":
            data = block.input
            for entry in data.get("leads", []):
                email = (entry.get("email") or "").strip()
                if not email or "@" not in email:
                    continue
                leads.append(
                    Lead(
                        email=email,
                        first_name=entry.get("first_name") or None,
                        last_name=entry.get("last_name") or None,
                        company=entry.get("company") or None,
                        title=entry.get("title") or None,
                        custom={
                            k: v for k, v in entry.items()
                            if k not in {"email", "first_name", "last_name", "company", "title"} and v
                        },
                    )
                )
            notes = data.get("notes", "") or ""
            break

    log.info("AI Ark extracted %d leads", len(leads))
    return leads, notes
