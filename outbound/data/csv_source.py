from __future__ import annotations

import csv
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from email_validator import EmailNotValidError, validate_email

from outbound.data.base import ICPCriteria, Lead
from outbound.db import connect

log = logging.getLogger(__name__)


DEFAULT_COLUMN_MAPPING = {
    "email": ["email", "Email", "EMAIL", "email_address"],
    "first_name": ["first_name", "First Name", "firstname", "First name"],
    "last_name": ["last_name", "Last Name", "lastname", "Last name"],
    "company": ["company", "Company", "company_name", "organization"],
    "title": ["title", "Title", "job_title", "Job Title"],
}


@dataclass
class CSVLeadSource:
    path: Path
    column_mapping: dict[str, list[str]] = field(default_factory=lambda: DEFAULT_COLUMN_MAPPING)
    name: str = "csv"

    def _pick_column(self, fieldnames: list[str], options: list[str]) -> str | None:
        lower_map = {f.lower(): f for f in fieldnames}
        for opt in options:
            if opt.lower() in lower_map:
                return lower_map[opt.lower()]
        return None

    def search(self, icp: ICPCriteria) -> Iterable[Lead]:
        with self.path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            fieldnames = reader.fieldnames or []
            cols = {
                key: self._pick_column(fieldnames, options)
                for key, options in self.column_mapping.items()
            }
            if not cols.get("email"):
                raise ValueError(
                    f"CSV {self.path} must contain an email column. Found: {fieldnames}"
                )
            for row in reader:
                email_raw = (row.get(cols["email"]) or "").strip()
                if not email_raw:
                    continue
                try:
                    valid = validate_email(email_raw, check_deliverability=False)
                except EmailNotValidError:
                    continue
                email = valid.normalized
                custom = {
                    k: v
                    for k, v in row.items()
                    if k not in cols.values() and v not in (None, "")
                }
                yield Lead(
                    email=email,
                    first_name=(row.get(cols["first_name"]) if cols["first_name"] else None) or None,
                    last_name=(row.get(cols["last_name"]) if cols["last_name"] else None) or None,
                    company=(row.get(cols["company"]) if cols["company"] else None) or None,
                    title=(row.get(cols["title"]) if cols["title"] else None) or None,
                    custom=custom,
                )


def import_csv(path: Path, icp_id: int) -> dict:
    """Import a CSV into the leads table, deduping against existing rows.

    Returns counts and the audit log row id.
    """
    if not path.exists():
        raise FileNotFoundError(f"CSV not found: {path}")

    icp = _load_icp_from_db(icp_id)
    source = CSVLeadSource(path=path)

    count_total = 0
    count_inserted = 0
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO lead_imports (source, path, icp_id) VALUES (?, ?, ?)",
            ("csv", str(path), icp_id),
        )
        import_id = int(cur.lastrowid)
        for lead in source.search(icp):
            count_total += 1
            existing = conn.execute(
                "SELECT id FROM leads WHERE email = ?", (lead.email,)
            ).fetchone()
            if existing:
                continue
            conn.execute(
                "INSERT INTO leads (email, first_name, last_name, company, title, custom_json, icp_id, import_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    lead.email,
                    lead.first_name,
                    lead.last_name,
                    lead.company,
                    lead.title,
                    json.dumps(lead.custom) if lead.custom else None,
                    icp_id,
                    import_id,
                ),
            )
            count_inserted += 1
        conn.execute(
            "UPDATE lead_imports SET count_total = ?, count_deduped = ? WHERE id = ?",
            (count_total, count_total - count_inserted, import_id),
        )
    return {
        "import_id": import_id,
        "count_total": count_total,
        "count_inserted": count_inserted,
        "count_deduped": count_total - count_inserted,
    }


def _load_icp_from_db(icp_id: int) -> ICPCriteria:
    with connect() as conn:
        row = conn.execute(
            "SELECT name, segment, filters_json, pain_hook FROM icps WHERE id = ?",
            (icp_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"ICP id {icp_id} not found")
    return ICPCriteria(
        name=row["name"],
        segment=row["segment"],
        filters=json.loads(row["filters_json"] or "{}"),
        pain_hook=row["pain_hook"] or "",
    )


def leads_for_icp(icp_id: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT email, first_name, last_name, company, title, custom_json FROM leads WHERE icp_id = ?",
            (icp_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def persist_leads(leads: list, icp_id: int, *, source: str, source_label: str) -> dict:
    """Persist a list of Lead objects into the DB with dedup. Mirrors import_csv's accounting."""
    if not leads:
        return {"import_id": None, "count_total": 0, "count_inserted": 0, "count_deduped": 0}

    count_total = 0
    count_inserted = 0
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO lead_imports (source, path, icp_id) VALUES (?, ?, ?)",
            (source, source_label, icp_id),
        )
        import_id = int(cur.lastrowid)
        for lead in leads:
            count_total += 1
            existing = conn.execute(
                "SELECT id FROM leads WHERE email = ?", (lead.email,)
            ).fetchone()
            if existing:
                continue
            conn.execute(
                "INSERT INTO leads (email, first_name, last_name, company, title, custom_json, icp_id, import_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    lead.email,
                    lead.first_name,
                    lead.last_name,
                    lead.company,
                    lead.title,
                    json.dumps(lead.custom) if lead.custom else None,
                    icp_id,
                    import_id,
                ),
            )
            count_inserted += 1
        conn.execute(
            "UPDATE lead_imports SET count_total = ?, count_deduped = ? WHERE id = ?",
            (count_total, count_total - count_inserted, import_id),
        )
    return {
        "import_id": import_id,
        "count_total": count_total,
        "count_inserted": count_inserted,
        "count_deduped": count_total - count_inserted,
    }
