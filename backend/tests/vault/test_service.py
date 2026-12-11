from unittest.mock import patch
from app.memory.vault.service import vault
from app.query.service import query_processor
from app.memory.vault.models import VaultNote, SearchResult


@patch("app.memory.vault.service.vault_search.search")
def test_vault_search(mock_search):
    mock_search.return_value = [
        SearchResult(
            note=VaultNote(title="North Star", path="/mock/North Star.md", content=""),
            score=1,
            matched_fields=["title"]
        )
    ]
    query = query_processor.process("North")

    results = vault.search(query)

    assert len(results) > 0

    assert results[0].note.title == "North Star"
