"""
Vision capabilities — Sprint 13 (architecture "vision.ocr", "vision.describe").
Local, no cloud: OCR via tesseract; describe returns grounded image facts
(dimensions/format) rather than hallucinated content.
"""
from functools import cached_property
from importlib.util import find_spec
from shutil import which

from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import (
    CapabilityAvailability, CapabilityCategory, CapabilityConfig, CapabilityContext,
    CapabilityDiagnostics, CapabilityManifest, CapabilityResult,
)
from app.security.permissions import permissions


class VisionOcrCapability(BaseCapability):
    def __init__(self):
        super().__init__(CapabilityManifest(
            id="vision.ocr", name="Vision OCR", version="1.0.0", author="System",
            description="Extract text from an image (local tesseract).",
            category=CapabilityCategory.VISION, permissions=["vision:read"],
            parameters={"image_path": {"type": "string"}},
        ), CapabilityConfig())

    def initialize(self, c): ...
    def validate(self, c):
        if not (c.runtime_state or {}).get("image_path"):
            raise ValueError("vision.ocr requires 'image_path'")
    def cleanup(self, c): ...
    @cached_property
    def availability(self) -> CapabilityAvailability:
        return 'ready' if find_spec('PIL') and find_spec('pytesseract') and which('tesseract') else 'unavailable'

    def health_check(self):
        return 'unknown'  # Dependency discovery does not exercise OCR.
    def estimate_cost(self, c): return 0.0
    def estimate_latency(self, c): return 400.0

    def execute(self, context, diagnostics):
        rs = context.runtime_state or {}
        img = permissions.resolve_if_allowed(rs["image_path"])
        if img is None:
            return CapabilityResult(success=False, status="failed", errors=["image path not allowed"])
        try:
            import pytesseract
            from PIL import Image
            with Image.open(img) as image:
                text = pytesseract.image_to_string(image)
            return CapabilityResult(success=True, status="completed",
                result={"text": text.strip(), "chars": len(text.strip())})
        except Exception as e:
            return CapabilityResult(success=False, status="failed", errors=[str(e)])


class VisionDescribeCapability(BaseCapability):
    def __init__(self):
        super().__init__(CapabilityManifest(
            id="vision.describe", name="Vision Describe", version="1.0.0", author="System",
            description="Return grounded image facts (dimensions/format/mode).",
            category=CapabilityCategory.VISION, permissions=["vision:read"],
            parameters={"image_path": {"type": "string"}},
        ), CapabilityConfig())

    def initialize(self, c): ...
    def validate(self, c):
        if not (c.runtime_state or {}).get("image_path"):
            raise ValueError("vision.describe requires 'image_path'")
    def cleanup(self, c): ...
    @cached_property
    def availability(self) -> CapabilityAvailability:
        return 'ready' if find_spec('PIL') else 'unavailable'

    def health_check(self): return 'unknown'
    def estimate_cost(self, c): return 0.0
    def estimate_latency(self, c): return 50.0

    def execute(self, context, diagnostics):
        rs = context.runtime_state or {}
        img = permissions.resolve_if_allowed(rs["image_path"])
        if img is None:
            return CapabilityResult(success=False, status="failed", errors=["image path not allowed"])
        try:
            from PIL import Image
            with Image.open(img) as image:
                facts = {"width": image.width, "height": image.height, "format": image.format, "mode": image.mode}
            return CapabilityResult(success=True, status="completed", result=facts)
        except Exception as e:
            return CapabilityResult(success=False, status="failed", errors=[str(e)])
