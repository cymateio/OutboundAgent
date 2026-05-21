"""Prompt composition: fuses agent craft + product brief into cached system prompts.

Every LLM call in the agent goes through one of these helpers. The CRAFT + BRIEF
prefix is identical across calls within the same model invocation pattern, so we
wrap it as a single cacheable block (Anthropic prompt caching, 5-minute TTL).

The task-specific instruction (per copywriter call, per classifier call, per
responder call) is appended without cache-control so each invocation can vary
the user-facing prompt without invalidating the cached prefix.
"""

from __future__ import annotations

from outbound.brief.loader import get_active_brief, load_craft_file


def _cached_block(text: str) -> dict:
    return {
        "type": "text",
        "text": text,
        "cache_control": {"type": "ephemeral"},
    }


def _plain_block(text: str) -> dict:
    return {"type": "text", "text": text}


def copy_system_blocks() -> list[dict]:
    """System prompt for the copywriter. CRAFT + BRIEF prefix is cached."""
    brief = get_active_brief()
    craft = load_craft_file("copy_principles.md")
    prefix = (
        "You are an expert cold-email copywriter writing on behalf of a specific product.\n\n"
        "## CRAFT (how to write cold email)\n\n"
        f"{craft}\n\n"
        "## BRIEF (the product you are selling)\n\n"
        f"{brief.as_system_block()}"
    )
    return [_cached_block(prefix)]


def icp_discovery_system_blocks() -> list[dict]:
    brief = get_active_brief()
    craft = load_craft_file("icp_principles.md")
    prefix = (
        "You help define ICPs (Ideal Customer Profiles) for B2B outbound campaigns.\n\n"
        "## CRAFT (how to define a good ICP)\n\n"
        f"{craft}\n\n"
        "## BRIEF (the product whose ICPs you are defining)\n\n"
        f"{brief.as_system_block()}"
    )
    return [_cached_block(prefix)]


def classifier_system_blocks() -> list[dict]:
    """System prompt for reply classification.

    The classifier needs the BRIEF too (to recognize product questions vs
    objections that map to brief content), but only the lighter pieces.
    """
    brief = get_active_brief()
    craft = load_craft_file("reply_taxonomy.md")
    brief_subset = "\n\n".join(
        [
            "# OBJECTIONS (from brief)",
            brief.objections_md,
            "# PRODUCT (one-liner for context)",
            brief.product_md.split("##", 1)[0] if "##" in brief.product_md else brief.product_md,
        ]
    )
    prefix = (
        "You classify replies to cold outreach emails.\n\n"
        "## CRAFT (reply taxonomy + how to score confidence)\n\n"
        f"{craft}\n\n"
        "## BRIEF (the product the original email was selling)\n\n"
        f"{brief_subset}"
    )
    return [_cached_block(prefix)]


def responder_system_blocks() -> list[dict]:
    """System prompt for drafting replies to qualified inbound responses."""
    brief = get_active_brief()
    copy_craft = load_craft_file("copy_principles.md")
    prefix = (
        "You draft replies to cold-outreach prospects who responded.\n"
        "You must reply in the brand voice. Keep replies under 80 words.\n"
        "Never invent product features. If the prospect asks something the brief doesn't answer,\n"
        "say you'll find out and return with the answer rather than guessing.\n\n"
        "## CRAFT (writing principles also apply to replies)\n\n"
        f"{copy_craft}\n\n"
        "## BRIEF (the product you are representing)\n\n"
        f"{brief.as_system_block()}"
    )
    return [_cached_block(prefix)]


def task_block(text: str) -> dict:
    """Wrap a task-specific addendum as an uncached system block."""
    return _plain_block(text)
