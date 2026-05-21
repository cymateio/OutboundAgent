from pathlib import Path

import pytest

from outbound.brief.loader import (
    BriefValidationError,
    get_active_brief,
    load_brief,
    reset_brief_cache,
)


def test_loads_real_smartlead_brief() -> None:
    brief = get_active_brief()
    assert "Smartlead" in brief.product_md
    assert len(brief.icp_segments.segments) >= 3
    assert brief.dir_hash  # non-empty


def test_brief_as_system_block_contains_all_sections() -> None:
    brief = get_active_brief()
    block = brief.as_system_block()
    for header in ["# PRODUCT", "# VALUE PROPS", "# OBJECTIONS", "# COMPETITORS", "# PRICING", "# VOICE"]:
        assert header in block


def test_missing_directory_raises() -> None:
    reset_brief_cache()
    with pytest.raises(BriefValidationError):
        load_brief(Path("/nonexistent/brief"))


def test_missing_files_raises(tmp_path: Path) -> None:
    bdir = tmp_path / "empty_brief"
    bdir.mkdir()
    (bdir / "product.md").write_text("only one file")
    with pytest.raises(BriefValidationError) as exc:
        load_brief(bdir)
    assert "missing" in str(exc.value)


def test_swappable_brief(tmp_path: Path, monkeypatch) -> None:
    """The brief should be swappable — point BRIEF_DIR at a new folder and get a different product."""
    bdir = tmp_path / "fake_product_brief"
    bdir.mkdir()
    (bdir / "product.md").write_text("# Product\n\n## Name\nFakeProduct\n")
    (bdir / "value_props.md").write_text("# Value Props\n\n1. Fake speed\n")
    (bdir / "objections.md").write_text("# Objections\n\n## 'too fake'\nNot fake.\n")
    (bdir / "competitors.md").write_text("# Competitors\n\nNone\n")
    (bdir / "pricing.md").write_text("# Pricing\n\n$0\n")
    (bdir / "voice.md").write_text("# Voice\n\nTerse.\n")
    (bdir / "icp_segments.yaml").write_text(
        "segments:\n  - name: test_seg\n    label: Test Segment\n    description: A test\n    filters: {}\n    pain_hook: Test pain\n"
    )

    brief = load_brief(bdir)
    assert "FakeProduct" in brief.product_md
    assert brief.icp_segments.segments[0].name == "test_seg"
