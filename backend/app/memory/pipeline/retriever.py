from typing import List

from app.memory.core.models import MemoryRecord, MemoryQuery
from app.memory.storage.base import MemoryStorage


class CandidateRetriever:
    """
    Retrieves all initial candidates from storage.
    """
    
    @classmethod
    def retrieve(cls, storage: MemoryStorage, query: MemoryQuery) -> List[MemoryRecord]:
        # For heuristic search, we retrieve all and filter.
        # Future optimization: push down indexing/filters to storage.
        return [record for record in storage.get_all() if record.session_id == query.session_id]
