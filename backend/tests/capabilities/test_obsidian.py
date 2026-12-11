"""Sprint 13.4 — Obsidian second-brain note capability (hermetic; temp vault)."""
from pathlib import Path

from app.mission.capabilities import capability_manager  # noqa: F401 register builtins
from app.capabilities.registry import capability_registry
from app.capabilities.executor import CapabilityExecutorLifecycle
from app.capabilities.core.models import CapabilityContext, CapabilityDiagnostics


fixture_lifecycle = CapabilityExecutorLifecycle(authorize=lambda capability, context: None)


def _ctx(state):
    return CapabilityContext(mission_id="m", graph_id="g", execution_id="e", node_id="n", runtime_state=state)


def test_obsidian_capability_registered():
    assert "obsidian.note" in capability_registry.ids()


def test_creates_linked_note(tmp_path, monkeypatch):
    from app.storage import service as storage_service
    monkeypatch.setattr(storage_service.storage, "root", tmp_path)

    cap = capability_registry.get("obsidian.note")
    result = fixture_lifecycle.execute(cap, _ctx({
        "note_type": "person",
        "title": "Jane Smith",
        "content": "Backend lead on the auth refactor.",
        "tags": ["person", "backend"],
        "links": ["Auth Refactor", "Backend Team"],
    }))
    assert result.success
    p = Path(result.result["path"])
    assert p.exists()
    assert p.parent.as_posix().endswith("jarvis/people")
    text = p.read_text()
    # frontmatter + tags + wikilink backlinks
    assert text.startswith("---")
    assert "type: person" in text
    assert "backend" in text
    assert "[[Auth Refactor]]" in text
    assert "[[Backend Team]]" in text


def test_note_creation_keeps_existing_note(tmp_path, monkeypatch):
    from app.storage import service as storage_service

    monkeypatch.setattr(storage_service.storage, 'root', tmp_path)
    cap = capability_registry.get('obsidian.note')
    first = fixture_lifecycle.execute(cap, _ctx({'title': 'Synthetic note', 'content': 'original text'}))
    assert first.success
    duplicate = fixture_lifecycle.execute(cap, _ctx({'title': 'Synthetic note', 'content': 'different text'}))
    assert not duplicate.success
    path = Path(first.result['path'])
    assert 'original text' in path.read_text()
    assert list(path.parent.iterdir()) == [path]


def test_managed_note_folder_must_be_owned_directory(tmp_path, monkeypatch):
    from app.storage import service as storage_service

    vault, unrelated = tmp_path / 'vault', tmp_path / 'unrelated'
    vault.mkdir()
    unrelated.mkdir()
    (vault / 'jarvis').symlink_to(unrelated, target_is_directory=True)
    monkeypatch.setattr(storage_service.storage, 'root', vault)
    result = fixture_lifecycle.execute(capability_registry.get('obsidian.note'), _ctx({'title': 'Synthetic note'}))
    assert not result.success and not list(unrelated.iterdir())


def test_daily_note_named_by_date(tmp_path, monkeypatch):
    from app.storage import service as storage_service
    monkeypatch.setattr(storage_service.storage, "root", tmp_path)
    cap = capability_registry.get("obsidian.note")
    result = fixture_lifecycle.execute(cap, _ctx({"note_type": "daily", "title": "Daily", "content": "notes"}))
    assert result.success
    assert Path(result.result["path"]).name.endswith(".md")
    assert Path(result.result["path"]).parent.as_posix().endswith("jarvis/daily")
