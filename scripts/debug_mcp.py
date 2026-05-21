"""Debug: print the full Anthropic response when calling with AI Ark MCP attached."""

from __future__ import annotations

import json

from anthropic import Anthropic

from outbound.config import get_settings


def main() -> None:
    s = get_settings()
    client = Anthropic(api_key=s.anthropic_api_key)

    payload_kwargs = dict(
        model=s.copy_model,
        max_tokens=4000,
        mcp_servers=[
            {
                "type": "url",
                "url": s.ai_ark_mcp_url,
                "name": "ai-ark",
            }
        ],
        system="You have access to AI Ark MCP tools. Call people_search to find 2 CEOs in New York with verified emails. Show me what you found in plain text.",
        messages=[{"role": "user", "content": "Find 2 CEOs in NYC with emails"}],
    )

    try:
        response = client.beta.messages.create(
            **payload_kwargs,
            betas=["mcp-client-2025-04-04"],
        )
    except TypeError as e:
        print(f"betas kwarg failed: {e}; retrying with extra_headers...")
        response = client.beta.messages.create(
            **payload_kwargs,
            extra_headers={"anthropic-beta": "mcp-client-2025-04-04"},
        )

    print("=" * 80)
    print(f"stop_reason: {response.stop_reason}")
    print(f"usage: {response.usage}")
    print(f"num content blocks: {len(response.content)}")
    print("=" * 80)
    for i, block in enumerate(response.content):
        btype = getattr(block, "type", "?")
        print(f"\n--- block {i}: type={btype} ---")
        if btype == "text":
            print(block.text[:1500])
        elif btype == "tool_use":
            print(f"name={block.name}")
            print(f"id={block.id}")
            print(f"input={json.dumps(block.input, indent=2)[:1000]}")
        elif btype == "mcp_tool_use":
            print(f"name={block.name}")
            print(f"server={getattr(block, 'server_name', '?')}")
            print(f"input={json.dumps(getattr(block, 'input', {}), indent=2)[:500]}")
        elif btype == "mcp_tool_result":
            print(f"tool_use_id={getattr(block, 'tool_use_id', '?')}")
            content = getattr(block, "content", [])
            for c in content[:2]:
                ctext = getattr(c, "text", str(c))
                print(f"  result: {ctext[:500]}")
        else:
            print(f"raw: {block}")


if __name__ == "__main__":
    main()
