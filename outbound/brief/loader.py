from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

import yaml

from outbound.brief.schema import Brief, ICPSegments
from outbound.config import get_settings

REQUIRED_FILES = {
    "product.md",
    "value_props.md",
    "objections.md",
    "competitors.md",
    "pricing.md",
    "voice.md",
    "icp_segments.yaml",
}


class BriefValidationError(Exception):
    pass


def load_brief(brief_dir: Path | None = None) -> Brief:
    settings = get_settings()
    bdir = (brief_dir or settings.brief_dir).resolve()

    if not bdir.exists() or not bdir.is_dir():
        raise BriefValidationError(f"Brief directory not found: {bdir}")

    missing = REQUIRED_FILES - {p.name for p in bdir.iterdir()}
    if missing:
        raise BriefValidationError(f"Brief at {bdir} is missing: {sorted(missing)}")

    def read(name: str) -> str:
        return (bdir / name).read_text(encoding="utf-8")

    icp_raw = yaml.safe_load(read("icp_segments.yaml"))
    try:
        icp_segments = ICPSegments.model_validate(icp_raw)
    except Exception as e:
        raise BriefValidationError(f"icp_segments.yaml failed validation: {e}") from e

    if not icp_segments.segments:
        raise BriefValidationError("icp_segments.yaml must contain at least one segment")

    hasher = hashlib.sha256()
    for name in sorted(REQUIRED_FILES):
        hasher.update(name.encode())
        hasher.update(b"\0")
        hasher.update((bdir / name).read_bytes())

    return Brief(
        product_md=read("product.md"),
        value_props_md=read("value_props.md"),
        objections_md=read("objections.md"),
        competitors_md=read("competitors.md"),
        pricing_md=read("pricing.md"),
        voice_md=read("voice.md"),
        icp_segments=icp_segments,
        dir_hash=hasher.hexdigest(),
        source_dir=str(bdir),
    )


@lru_cache(maxsize=4)
def cached_brief(brief_dir_str: str) -> Brief:
    return load_brief(Path(brief_dir_str))


def get_active_brief() -> Brief:
    return cached_brief(str(get_settings().brief_dir.resolve()))


def reset_brief_cache() -> None:
    cached_brief.cache_clear()


def upsert_brief_revision(brief: Brief) -> int:
    """Persist the brief fingerprint and return the revision id."""
    from outbound.db import connect

    summary = brief.short_summary()
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM brief_revisions WHERE dir_hash = ?",
            (brief.dir_hash,),
        ).fetchone()
        if row:
            return int(row["id"])
        cur = conn.execute(
            "INSERT INTO brief_revisions (dir_hash, summary) VALUES (?, ?)",
            (brief.dir_hash, summary),
        )
        return int(cur.lastrowid)


def craft_dir() -> Path:
    """Path to the agent's craft markdown bundle."""
    return Path(__file__).resolve().parent.parent / "craft"


def load_craft_file(name: str) -> str:
    path = craft_dir() / name
    if not path.exists():
        raise FileNotFoundError(f"Craft file missing: {path}")
    return path.read_text(encoding="utf-8")
