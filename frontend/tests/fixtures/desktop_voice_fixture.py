"""Acceptance bundle only: exercise local transport without calling any model provider."""
import json
import os

from desktop_backend import main

if __name__ == '__main__':
    if os.environ.get('JARVIS_DESKTOP_LOCAL_ONLY') != '1':
        raise SystemExit('This Runtime fixture requires packaged local-only mode.')
    from app.llm.provider import llm_provider

    def response(*, messages, **kwargs):
        if messages[-1]['content'].startswith('# Wake Greeting\n'):
            return json.dumps({
                'should_greet': True,
                'reason': 'Local acceptance fixture',
                'greeting_text': 'The wake greeting fixture is ready.',
                'priority': 'normal',
            })
        return 'The local voice fixture is ready.'

    def stream(**kwargs):
        yield response(**kwargs)

    llm_provider.chat = response
    llm_provider.stream = stream
    main()
