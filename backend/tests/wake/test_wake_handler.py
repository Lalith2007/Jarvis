"""
Tests for wake context builder and Hermes wake handler.
"""

from unittest.mock import MagicMock, patch

import pytest

from app.wake.context import build_wake_context, _classify_time_of_day
from app.wake.session import WakeSessionManager


class TestClassifyTimeOfDay:
    def test_late_night(self):
        assert _classify_time_of_day(3) == "late_night"

    def test_morning(self):
        assert _classify_time_of_day(9) == "morning"

    def test_afternoon(self):
        assert _classify_time_of_day(14) == "afternoon"

    def test_evening(self):
        assert _classify_time_of_day(19) == "evening"

    def test_night(self):
        assert _classify_time_of_day(22) == "night"

    def test_boundary_morning(self):
        assert _classify_time_of_day(6) == "morning"

    def test_boundary_afternoon(self):
        assert _classify_time_of_day(12) == "afternoon"

    def test_boundary_evening(self):
        assert _classify_time_of_day(17) == "evening"

    def test_boundary_night(self):
        assert _classify_time_of_day(21) == "night"


class TestBuildWakeContext:
    @pytest.fixture(autouse=True)
    def reset_wake_session(self):
        from app.wake.session import wake_session_manager
        wake_session_manager.reset()
        yield
        wake_session_manager.reset()

    def test_returns_dict(self):
        ctx = build_wake_context()
        assert isinstance(ctx, dict)

    def test_contains_required_keys(self):
        ctx = build_wake_context()
        required = [
            "current_time", "time_of_day", "hour", "day_of_week",
            "first_interaction_of_day", "seconds_since_last_greeting",
            "within_cooldown_window", "cooldown_seconds", "session_active",
            "session_greeting_count", "active_background_missions",
            "system_health",
        ]
        for key in required:
            assert key in ctx, f"Missing key: {key}"

    def test_first_interaction_true_initially(self):
        ctx = build_wake_context()
        assert ctx["first_interaction_of_day"] is True

    def test_no_seconds_since_greeting_initially(self):
        ctx = build_wake_context()
        assert ctx["seconds_since_last_greeting"] is None

    def test_not_within_cooldown_initially(self):
        ctx = build_wake_context()
        assert ctx["within_cooldown_window"] is False

    def test_unverified_wake_never_reads_private_workload(self, monkeypatch):
        from app.mission.service import mission_service
        monkeypatch.setattr(mission_service, 'for_session', lambda _: pytest.fail('private mission query'))
        ctx = build_wake_context(session_id='prior-owner-session')
        assert ctx['speaker_role'] == 'unknown' and ctx['active_background_missions'] == 0

    @pytest.mark.parametrize(('role', 'expected'), [('guest', 'guest'), ('owner', 'unknown')])
    def test_sample_alone_never_identifies_owner_or_exposes_profile(self, monkeypatch, role, expected):
        from app import speaker
        from app.speaker.models import RecognitionResult, SpeakerRole
        manager = MagicMock(is_ready=True)
        manager.recognize.return_value = RecognitionResult(
            speaker_name='private name', role=SpeakerRole(role), confidence=0.93)
        monkeypatch.setattr(speaker, 'voice_identity_manager', manager)
        ctx = build_wake_context(speaker_audio=b'synthetic')
        manager.recognize.assert_called_once_with(b'synthetic')
        assert ctx['speaker_role'] == expected
        assert 'private name' not in str(ctx) and 'speaker_confidence' not in ctx

    def test_system_health_returns_string(self):
        ctx = build_wake_context()
        assert isinstance(ctx["system_health"], str)

    def test_hour_is_integer(self):
        ctx = build_wake_context()
        assert isinstance(ctx["hour"], int)
        assert 0 <= ctx["hour"] <= 23


class TestHermesHandleWake:
    """Tests for Hermes.handle_wake() — verifies it creates system missions."""

    @pytest.fixture(autouse=True)
    def reset_state(self):
        from app.wake.session import wake_session_registry
        from app.memory.conversation.service import conversation
        from app.mission.service import mission_service
        wake_session_registry.reset_all()
        conversation.clear()
        mission_service.clear()
        yield
        wake_session_registry.reset_all()
        conversation.clear()
        mission_service.clear()

    @pytest.fixture(autouse=True)
    def patch_llm(self, monkeypatch):
        from app.llm import orchestrator as orchestrator_module
        from app.llm import provider as provider_module

        mock_provider = MagicMock()
        decision = '{"should_greet":true,"reason":"fixture","greeting_text":"Hello there.","priority":"normal"}'
        mock_provider.chat.return_value = decision
        def stream(**kwargs):
            yield decision[:30]
            yield decision[30:]

        mock_provider.stream.side_effect = stream

        monkeypatch.setattr(provider_module, "llm_provider", mock_provider)
        monkeypatch.setattr(orchestrator_module, "llm_provider", mock_provider)
        yield mock_provider

    def test_handle_wake_yields_payloads(self):
        from app.agents.hermes.service import hermes
        from app.delivery.models import DeliveryPayload

        payloads = list(hermes.handle_wake())
        assert all(isinstance(p, DeliveryPayload) for p in payloads)
        assert ''.join(p.content for p in payloads if p.type == 'chunk') == 'Hello there.'
        assert payloads[-1].type == 'done'

    @pytest.mark.parametrize('text', ['Ready, Sir.', 'For you Ｓｉｒ? Always'])
    def test_unverified_wake_blocks_owner_greeting_before_delivery(self, patch_llm, text):
        from app.agents.hermes.service import hermes
        import json
        decision = json.dumps(dict(should_greet=True, greeting_text=text, reason='test', priority='normal'))
        patch_llm.stream.side_effect = lambda **kwargs: (part for part in [decision])
        patch_llm.chat.return_value = decision
        with patch('app.wake.controller.delivery_layer.speak') as speak:
            payloads = list(hermes.handle_wake())
        assert [p.type for p in payloads] == ['error']
        speak.assert_not_called()

    def test_handle_wake_does_not_persist_conversation(self):
        from app.agents.hermes.service import hermes
        from app.memory.conversation.service import conversation

        list(hermes.handle_wake())
        assert len(conversation.history()) == 0

    def test_text_fallback_does_not_consume_playback_cooldown(self):
        from app.agents.hermes.service import hermes
        from app.wake.session import wake_session_registry

        list(hermes.handle_wake(session_id='test-wake-fallback'))
        mgr = wake_session_registry.get_manager("desktop", 'test-wake-fallback')
        session = mgr.active_session
        assert session is not None
        assert session.greeting_count == 0

    def test_handle_wake_disabled(self):
        from app.agents.hermes.service import hermes

        with patch("app.wake.controller.settings") as mock_settings:
            mock_settings.GREETING_ENABLED = False
            payloads = list(hermes.handle_wake())
            assert len(payloads) == 0

    def test_handle_wake_skip_greeting(self, monkeypatch):
        from app.agents.hermes.service import hermes
        from app.llm import orchestrator as orchestrator_module
        from app.llm import provider as provider_module

        mock_provider = MagicMock()
        decision = '{"should_greet":false,"reason":"fixture","greeting_text":"","priority":"none"}'
        mock_provider.chat.return_value = decision
        def stream(**kwargs):
            yield decision

        mock_provider.stream.side_effect = stream
        monkeypatch.setattr(provider_module, "llm_provider", mock_provider)
        monkeypatch.setattr(orchestrator_module, "llm_provider", mock_provider)

        payloads = list(hermes.handle_wake(session_id='test-wake-skip'))
        from app.wake.session import wake_session_registry

        assert [p.type for p in payloads] == ['skip']
        assert wake_session_registry.get_manager('desktop', 'test-wake-skip').active_session.greeting_count == 0

    def test_handle_wake_creates_mission(self):
        from app.agents.hermes.service import hermes
        from app.mission.service import mission_service

        list(hermes.handle_wake())
        missions = mission_service.all()
        assert len(missions) >= 1
        wake_missions = [
            m for m in missions
            if m.metadata.get("mission_type") == "wake_greeting"
        ]
        assert len(wake_missions) >= 1
