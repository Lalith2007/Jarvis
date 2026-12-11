"""Tests for WakeController and _parse_greeting_decision."""
import pytest
from pydantic import ValidationError

from app.wake.controller import _parse_greeting_decision
from app.wake.models import GreetingPriority


class TestParseGreetingDecision:

    def test_valid_json_greet(self):
        raw = '{"should_greet": true, "reason": "first of day", "greeting_text": "Good morning.", "priority": "normal"}'
        d = _parse_greeting_decision(raw)
        assert d.should_greet is True
        assert d.greeting_text == "Good morning."
        assert d.priority == GreetingPriority.NORMAL

    def test_valid_json_skip(self):
        raw = '{"should_greet": false, "reason": "cooldown", "greeting_text": "", "priority": "none"}'
        d = _parse_greeting_decision(raw)
        assert d.should_greet is False
        assert d.priority == GreetingPriority.NONE

    @pytest.mark.parametrize('raw', ['[SKIP_GREETING]', 'I think [SKIP_GREETING] is best here.',
                                    'Good evening, sir.', '{broken json here', '{}',
                                    '{"should_greet": true, "reason": "empty", "greeting_text": "", "priority": "normal"}'])
    def test_non_decisions_are_not_spoken(self, raw):
        with pytest.raises(ValidationError):
            _parse_greeting_decision(raw)

    def test_whitespace_handling(self):
        raw = '  {"should_greet": true, "reason": "test", "greeting_text": "Hi.", "priority": "high"}  '
        d = _parse_greeting_decision(raw)
        assert d.should_greet is True
        assert d.priority == GreetingPriority.HIGH
