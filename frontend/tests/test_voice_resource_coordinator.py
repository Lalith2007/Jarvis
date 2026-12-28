"""Studio scheduling checks with disposable operations, not model inference."""
import asyncio
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

ENTRY = Path(__file__).resolve().parents[1] / 'electron/macos/jarvis2-studio.py'
SPEC = importlib.util.spec_from_file_location('studio_voice_resources', ENTRY)
studio = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(studio)


class VoiceResourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_inference_is_single_flight_without_queueing_payloads(self):
        resources = studio.VoiceResourceCoordinator()
        started, release = asyncio.Event(), asyncio.Event()

        async def transcribe():
            started.set()
            await release.wait()
            return SimpleNamespace(status_code=200)

        async def synthesize():
            return SimpleNamespace(status_code=200)

        task = asyncio.create_task(resources.run(transcribe))
        try:
            await asyncio.wait_for(started.wait(), 1)
            with self.assertRaises(studio.VoiceResourcesBusy):
                await resources.run(synthesize)
        finally:
            release.set()
            await asyncio.wait_for(task, 1)
        self.assertEqual((await resources.run(synthesize)).status_code, 200)

    async def test_pressure_declines_before_work_and_recovers_without_replay(self):
        events = []
        levels = iter([4, None, 1])
        resources = studio.VoiceResourceCoordinator(report=events.append, pressure=lambda: next(levels))

        async def operation():
            events.append('work')
            return SimpleNamespace(status_code=200)

        for kind in (b'S', b'T'):
            with self.assertRaises(studio.VoiceResourcesUnavailable):
                await resources.run(operation, kind=kind)
        self.assertEqual(events, [])
        self.assertFalse(resources.unavailable)
        await resources.run(operation)
        self.assertEqual(events, [b'S', 'work', b'D'])

    async def test_opaque_worker_timeout_does_not_allow_another_model_job(self):
        for status in (503, 504):
            with self.subTest(status=status):
                resources = studio.VoiceResourceCoordinator()

                async def abandoned():
                    return SimpleNamespace(status_code=status)

                self.assertEqual((await resources.run(abandoned)).status_code, status)
                with self.assertRaises(studio.VoiceResourcesUnavailable):
                    await resources.run(abandoned)

    async def test_cancelled_await_does_not_prove_worker_stopped(self):
        resources = studio.VoiceResourceCoordinator()

        async def cancelled():
            raise asyncio.CancelledError

        with self.assertRaises(asyncio.CancelledError):
            await resources.run(cancelled)
        with self.assertRaises(studio.VoiceResourcesUnavailable):
            await resources.run(cancelled)

    async def test_worker_reports_only_admission_and_terminal_events(self):
        for status, outcome in ((422, b'D'), (504, b'F')):
            events = []
            resources = studio.VoiceResourceCoordinator(report=events.append)

            async def request():
                self.assertEqual(events, [b'S'])
                return SimpleNamespace(status_code=status)

            await resources.run(request, kind=b'S')
            self.assertEqual(events, [b'S', outcome])

    async def test_normal_validation_failure_does_not_poison_the_slot(self):
        resources = studio.VoiceResourceCoordinator()

        async def rejected():
            return SimpleNamespace(status_code=422)

        for _ in range(2):
            self.assertEqual((await resources.run(rejected)).status_code, 422)
