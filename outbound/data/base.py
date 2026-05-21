from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Protocol


@dataclass
class Lead:
    email: str
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    title: str | None = None
    custom: dict = field(default_factory=dict)


@dataclass
class ICPCriteria:
    name: str
    segment: str
    filters: dict
    pain_hook: str = ""


class LeadSource(Protocol):
    """Pluggable lead source. v1: CSVLeadSource. Future: SmartProspect, Apollo."""

    name: str

    def search(self, icp: ICPCriteria) -> Iterable[Lead]: ...
