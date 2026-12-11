"""Playwright ownership tests with fake contexts or an explicitly provisioned loopback fixture."""
import os
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread, get_ident

import pytest

from app.browser.driver import PlaywrightDriver


@pytest.fixture
def reviewed_browser_version(monkeypatch):
    monkeypatch.setattr(PlaywrightDriver, '_expected_chromium_version', staticmethod(lambda: '149.0.7827.55'))


class OwnedBrowser:
    def __init__(self):
        self.owner = get_ident()
        self.version = '149.0.7827.55'
        self.chromium = self
        self.contexts = []
        self.closed = False
        self.stopped = False

    def check(self):
        assert get_ident() == self.owner

    def launch(self, *, headless, timeout):
        self.check()
        assert headless and timeout > 0
        return self

    def new_context(self, *, accept_downloads):
        self.check()
        assert not accept_downloads
        context = OwnedContext(self)
        self.contexts.append(context)
        return context

    def close(self):
        self.check()
        self.closed = True

    def stop(self):
        self.check()
        self.stopped = True


class OwnedContext:
    def __init__(self, browser):
        self.browser = browser
        self.url = 'about:blank'
        self.closed = False

    def set_default_timeout(self, timeout):
        assert timeout > 0

    def new_page(self):
        self.browser.check()
        return self

    def goto(self, url, *, wait_until):
        self.browser.check()
        assert wait_until == 'domcontentloaded'
        self.url = url

    def title(self):
        self.browser.check()
        return self.url

    def cookies(self):
        self.browser.check()
        return [{'fixture-origin': self.url}]

    def close(self):
        self.browser.check()
        self.closed = True


def test_native_driver_owns_thread_and_isolates_contexts(monkeypatch, reviewed_browser_version):
    browsers = []

    def start():
        browser = OwnedBrowser()
        browsers.append(browser)
        return browser

    driver = PlaywrightDriver()
    monkeypatch.setattr(driver, '_start_playwright', start)
    with ThreadPoolExecutor(max_workers=2) as callers:
        try:
            assert not driver.available()
            assert callers.submit(driver.navigate, 'alice', 'https://alice.invalid').result()['url'].endswith('alice.invalid')
            assert driver.available()
            assert callers.submit(driver.cookies, 'bob').result() == []
            driver.navigate('bob', 'https://bob.invalid')
            assert driver.cookies('alice') == [{'fixture-origin': 'https://alice.invalid'}]
            driver.close('alice')
            assert driver.cookies('alice') == []
            with pytest.raises(PermissionError):
                driver.extract('alice')
            assert browsers[0].contexts[0].closed and not browsers[0].contexts[1].closed
        finally:
            driver.shutdown()
    assert all(context.closed for context in browsers[0].contexts)
    assert browsers[0].closed and browsers[0].stopped
    with pytest.raises(RuntimeError):
        driver.navigate('charlie', 'https://charlie.invalid')


def test_wrong_browser_revision_never_opens_context(monkeypatch, reviewed_browser_version):
    browsers = []

    def start():
        browser = OwnedBrowser()
        browser.version = '151.0.1.0'
        browsers.append(browser)
        return browser

    driver = PlaywrightDriver()
    monkeypatch.setattr(driver, '_start_playwright', start)
    try:
        with pytest.raises(RuntimeError, match='Browser version does not match'):
            driver.navigate('alice', 'https://alice.invalid')
        assert not driver.available()
    finally:
        driver.shutdown()
    assert len(browsers) == 1 and not browsers[0].contexts and browsers[0].closed and browsers[0].stopped


def test_failed_browser_launch_stops_partial_playwright_owner(monkeypatch, reviewed_browser_version):
    browsers = []

    class Broken(OwnedBrowser):
        def launch(self, **kwargs):
            raise RuntimeError('fixture startup failure')

    def start():
        browser = Broken()
        browsers.append(browser)
        return browser

    driver = PlaywrightDriver()
    monkeypatch.setattr(driver, '_start_playwright', start)
    try:
        with pytest.raises(RuntimeError, match='Browser startup failed'):
            driver.navigate('alice', 'https://alice.invalid')
    finally:
        driver.shutdown()
    assert len(browsers) == 1 and browsers[0].stopped


def test_pinned_shell_navigates_extracts_and_closes_on_loopback():
    port = os.getenv('JARVIS_TEST_LOOPBACK_PORT')
    if not port or os.getenv('JARVIS_TEST_PINNED_BROWSER') != '1':
        pytest.skip('Requires the exact Chromium shell and an explicitly permitted loopback port')

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            if self.path == '/owner':
                self.send_header('Set-Cookie', 'fixture=owner; SameSite=Strict; Path=/')
            self.end_headers()
            self.wfile.write(b'<title>Local test</title><p id="proof">Pinned browser</p>')

        def log_message(self, *_):
            pass

    driver = PlaywrightDriver()
    with ThreadingHTTPServer(('127.0.0.1', int(port)), Fixture) as server:
        host = f'http://127.0.0.1:{port}'
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            assert not driver.available()
            assert driver.navigate('owner', host + '/owner')['title'] == 'Local test'
            assert driver.available()
            assert driver.extract('owner', '#proof') == 'Pinned browser'
            assert [item['name'] for item in driver.cookies('owner')] == ['fixture']
            driver.navigate('guest', host + '/guest')
            assert driver.cookies('guest') == []
            driver.close('owner')
            with pytest.raises(PermissionError):
                driver.extract('owner', '#proof')
        finally:
            driver.shutdown()
            server.shutdown()
            thread.join(timeout=5)
    assert not driver.available() and not thread.is_alive()
