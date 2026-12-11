import json

import pytest

from app.agents.hermes.models import PromptContext
from app.athena.engines.orchestrator import athena
from app.llm import orchestrator
from app.security.conversation import SESSION_TOKEN_HEADER, new_session


@pytest.mark.parametrize('transport', ['voice', 'text'])
def test_athena_voice_plan_reaches_runtime_prompt(authenticated_client, monkeypatch, transport):
    selected = []

    def generate(*, messages, **_):
        selected.append(messages)
        yield 'Fixture answer.'

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', generate)
    session_id, token = new_session()
    response = authenticated_client.post('/api/chat/stream', headers={SESSION_TOKEN_HEADER: token}, json={
        'message': 'Hello.', 'session_id': session_id, 'transport': transport,
    })
    assert response.status_code == 200
    terminal = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')][-1]
    assert terminal['type'] == 'done'
    assert len(selected) == 1
    assert ('# Spoken response' in selected[0][0]['content']) is (transport == 'voice')
    assert selected[0][-1] == {'role': 'user', 'content': 'Hello.'}


def test_wake_plan_is_spoken_without_changing_wake_intent():
    context = PromptContext(system_prompt='', user_query='Check the weather', metadata={'mission_type': 'wake_greeting'})
    assert athena.analyze(context).response_style == 'spoken'
