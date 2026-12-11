from types import ModuleType, SimpleNamespace
import sys

from app.capabilities.builtin import vision_cap
from app.capabilities.core.models import CapabilityContext, CapabilityDiagnostics


def test_ocr_missing_library_is_unavailable_not_failed_health(monkeypatch):
    monkeypatch.setattr(vision_cap, 'find_spec', lambda name: object() if name == 'PIL' else None)
    monkeypatch.setattr(vision_cap, 'which', lambda _: '/fixture/tesseract')
    capability = vision_cap.VisionOcrCapability()
    assert capability.availability == 'unavailable'
    assert capability.health_check() == 'unknown'


def test_vision_reads_header_and_ocr_closes_image(monkeypatch, tmp_path):
    class OpenImage:
        def __enter__(self):
            return SimpleNamespace(width=3, height=5, format='PNG', mode='RGB')

        def __exit__(self, *_):
            closed.append(True)

    closed = []
    pil = ModuleType('PIL')
    pil.Image = SimpleNamespace(open=lambda _: OpenImage())
    monkeypatch.setitem(sys.modules, 'PIL', pil)
    monkeypatch.setitem(sys.modules, 'pytesseract', SimpleNamespace(image_to_string=lambda _: ' Synthetic OCR '))
    monkeypatch.setattr(vision_cap.permissions, 'resolve_if_allowed', lambda _: tmp_path / 'image.png')
    context = CapabilityContext(mission_id='m', graph_id='g', execution_id='e', node_id='n',
                                runtime_state={'image_path': 'image.png'})
    describe = vision_cap.VisionDescribeCapability().execute(context, CapabilityDiagnostics())
    ocr = vision_cap.VisionOcrCapability().execute(context, CapabilityDiagnostics())
    assert describe.success and describe.result == {'width': 3, 'height': 5, 'format': 'PNG', 'mode': 'RGB'}
    assert ocr.success and ocr.result == {'text': 'Synthetic OCR', 'chars': 13}
    assert closed == [True, True]
