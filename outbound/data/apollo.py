"""Stub for Apollo.io lead-finder integration.

Apollo's `/v1/mixed_people/search` is the search endpoint. Implement when needed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from outbound.data.base import ICPCriteria, Lead


@dataclass
class ApolloLeadSource:
    api_key: str = ""
    name: str = "apollo"

    def search(self, icp: ICPCriteria) -> Iterable[Lead]:
        raise NotImplementedError(
            "ApolloLeadSource is a stub. Implement against /v1/mixed_people/search "
            "when Apollo is selected as the lead provider."
        )
