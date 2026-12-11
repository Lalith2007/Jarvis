"""
Tests for WakeSessionManager.

Validates cooldown tracking, session lifecycle, and expiry behavior.
"""

import time
from unittest.mock import patch

import pytest

from app.wake.session import WakeSessionManager, WakeSession


@pytest.fixture
def manager():
    m = WakeSessionManager()
    yield m
    m.reset()


class TestSessionLifecycle:
    def test_no_active_session_initially(self, manager):
        assert manager.active_session is None
        assert not manager.session_active

    def test_begin_creates_session(self, manager):
        session = manager.begin_or_resume()
        assert isinstance(session, WakeSession)
        assert manager.session_active

    def test_resume_returns_same_session(self, manager):
        s1 = manager.begin_or_resume()
        s2 = manager.begin_or_resume()
        assert s1 is s2

    def test_reset_clears_session(self, manager):
        manager.begin_or_resume()
        manager.reset()
        assert not manager.session_active

    def test_session_expires_after_timeout(self, manager):
        with patch("app.wake.session.settings") as mock_settings:
            mock_settings.SESSION_TIMEOUT_SECONDS = 1
            mock_settings.GREETING_COOLDOWN_SECONDS = 300
            manager.begin_or_resume()
            manager._session.last_activity_at = time.time() - 2
            assert not manager.session_active


class TestFirstInteraction:
    def test_first_interaction_when_no_session(self, manager):
        assert manager.is_first_interaction

    def test_first_interaction_when_no_greetings(self, manager):
        manager.begin_or_resume()
        assert manager.is_first_interaction

    def test_not_first_after_greeting(self, manager):
        manager.begin_or_resume()
        manager.record_greeting()
        assert not manager.is_first_interaction


class TestCooldown:
    def test_not_in_cooldown_initially(self, manager):
        assert not manager.within_cooldown

    def test_not_in_cooldown_before_any_greeting(self, manager):
        manager.begin_or_resume()
        assert not manager.within_cooldown

    def test_in_cooldown_after_greeting(self, manager):
        with patch("app.wake.session.settings") as mock_settings:
            mock_settings.GREETING_COOLDOWN_SECONDS = 300
            mock_settings.SESSION_TIMEOUT_SECONDS = 1800
            manager.begin_or_resume()
            manager.record_greeting()
            assert manager.within_cooldown

    def test_cooldown_expires(self, manager):
        with patch("app.wake.session.settings") as mock_settings:
            mock_settings.GREETING_COOLDOWN_SECONDS = 1
            mock_settings.SESSION_TIMEOUT_SECONDS = 1800
            manager.begin_or_resume()
            manager.record_greeting()
            manager._session.last_greeting_at = time.time() - 2
            assert not manager.within_cooldown

    def test_seconds_since_last_greeting_none_when_no_greeting(self, manager):
        manager.begin_or_resume()
        assert manager.seconds_since_last_greeting is None

    def test_seconds_since_last_greeting_tracks(self, manager):
        with patch("app.wake.session.settings") as mock_settings:
            mock_settings.SESSION_TIMEOUT_SECONDS = 1800
            mock_settings.GREETING_COOLDOWN_SECONDS = 300
            manager.begin_or_resume()
            manager.record_greeting()
            elapsed = manager.seconds_since_last_greeting
            assert elapsed is not None
            assert elapsed >= 0


class TestGreetingCount:
    def test_count_starts_at_zero(self, manager):
        session = manager.begin_or_resume()
        assert session.greeting_count == 0

    def test_count_increments(self, manager):
        manager.begin_or_resume()
        manager.record_greeting()
        manager.record_greeting()
        assert manager.active_session.greeting_count == 2


class TestTouch:
    def test_touch_updates_activity(self, manager):
        manager.begin_or_resume()
        old_activity = manager._session.last_activity_at
        time.sleep(0.01)
        manager.touch()
        assert manager._session.last_activity_at > old_activity


class TestSessionRegistry:
    @pytest.fixture
    def registry(self):
        from app.wake.session import WakeSessionRegistry
        return WakeSessionRegistry()

    def test_get_manager_creates_per_client(self, registry):
        desktop = registry.get_manager("desktop")
        mobile = registry.get_manager("mobile")
        assert desktop is not mobile

    def test_get_manager_same_client_returns_same(self, registry):
        a = registry.get_manager("desktop")
        b = registry.get_manager("desktop")
        assert a is b

    def test_reset_all_clears_sessions(self, registry):
        mgr = registry.get_manager("desktop")
        mgr.begin_or_resume()
        assert mgr.active_session is not None
        registry.reset_all()
        fresh = registry.get_manager("desktop")
        assert fresh.active_session is None

    def test_default_client_type(self, registry):
        mgr = registry.get_manager()
        assert mgr is registry.get_manager("desktop")
