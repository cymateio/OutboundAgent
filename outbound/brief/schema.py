from __future__ import annotations

from pydantic import BaseModel, Field


class ICPSegment(BaseModel):
    name: str
    label: str
    description: str
    filters: dict
    pain_hook: str = ""


class ICPSegments(BaseModel):
    segments: list[ICPSegment]


class Brief(BaseModel):
    """Structured payload assembled from the brief/ directory."""

    product_md: str
    value_props_md: str
    objections_md: str
    competitors_md: str
    pricing_md: str
    voice_md: str
    icp_segments: ICPSegments

    dir_hash: str = Field(description="SHA256 of concatenated source files for cache-keying")
    source_dir: str = Field(description="Absolute path the brief was loaded from")

    def as_system_block(self) -> str:
        """Render the brief as a single text block for inclusion in LLM system prompts."""
        return "\n\n".join(
            [
                "# PRODUCT",
                self.product_md,
                "# VALUE PROPS",
                self.value_props_md,
                "# OBJECTIONS",
                self.objections_md,
                "# COMPETITORS",
                self.competitors_md,
                "# PRICING",
                self.pricing_md,
                "# VOICE",
                self.voice_md,
            ]
        )

    def short_summary(self) -> str:
        """One-line description for the CLI."""
        first_line = self.product_md.splitlines()[0] if self.product_md else ""
        return f"{first_line} ({len(self.icp_segments.segments)} ICP segments)"
