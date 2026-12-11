"""Speaker enrollment capability — executes voice enrollment through the mission pipeline."""
from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import (
    CapabilityCategory,
    CapabilityConfig,
    CapabilityContext,
    CapabilityDiagnostics,
    CapabilityManifest,
    CapabilityResult,
)


class SpeakerEnrollCapability(BaseCapability):
    def __init__(self):
        super().__init__(
            CapabilityManifest(
                id="speaker.enroll",
                name="Speaker Enroll",
                version="1.0.0",
                author="System",
                description="Enrolls a speaker voice profile given audio and consent.",
                category=CapabilityCategory.SYSTEM,
                permissions=["speaker:enroll"],
                parameters={
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "audio_base64": {"type": "string"},
                    "confidence_threshold": {"type": "number"},
                },
            ),
            CapabilityConfig(),
        )

    def initialize(self, context): ...
    def cleanup(self, context): ...
    def health_check(self):
        try:
            from app.speaker import voice_identity_manager
            return "healthy" if voice_identity_manager.is_ready else "degraded"
        except Exception:
            return "failed"
    def estimate_cost(self, context): return 0.0
    def estimate_latency(self, context): return 500.0

    def validate(self, context):
        rs = context.runtime_state or {}
        args = rs.get("arguments", rs)
        if not args.get("name"):
            raise ValueError("speaker.enroll requires 'name'")
        if not args.get("audio_base64"):
            raise ValueError("speaker.enroll requires 'audio_base64'")

    def execute(self, context, diagnostics):
        from app.speaker import voice_identity_manager, EnrollmentRequest, SpeakerRole

        rs = context.runtime_state or {}
        args = rs.get("arguments", rs)

        role_str = args.get("role", "guest")
        role = SpeakerRole.OWNER if role_str == "owner" else SpeakerRole.GUEST

        request = EnrollmentRequest(
            name=args["name"],
            role=role,
            audio_base64=args["audio_base64"],
            confidence_threshold=float(args.get("confidence_threshold", 0.75)),
        )

        try:
            profile = voice_identity_manager.enroll(request)
            return CapabilityResult(
                success=True,
                result=f"Enrolled {profile.name} as {profile.role.value} (id: {profile.id})",
            )
        except Exception as e:
            return CapabilityResult(success=False, errors=[str(e)])


class SpeakerRecognizeCapability(BaseCapability):
    def __init__(self):
        super().__init__(
            CapabilityManifest(
                id="speaker.recognize",
                name="Speaker Recognize",
                version="1.0.0",
                author="System",
                description="Recognizes a speaker from audio bytes.",
                category=CapabilityCategory.SYSTEM,
                permissions=["speaker:recognize"],
                parameters={"audio_base64": {"type": "string"}},
            ),
            CapabilityConfig(),
        )

    def initialize(self, context): ...
    def cleanup(self, context): ...
    def health_check(self):
        try:
            from app.speaker import voice_identity_manager
            return "healthy" if voice_identity_manager.is_ready else "degraded"
        except Exception:
            return "failed"
    def estimate_cost(self, context): return 0.0
    def estimate_latency(self, context): return 300.0

    def validate(self, context):
        rs = context.runtime_state or {}
        args = rs.get("arguments", rs)
        if not args.get("audio_base64"):
            raise ValueError("speaker.recognize requires 'audio_base64'")

    def execute(self, context, diagnostics):
        import base64
        from app.speaker import voice_identity_manager

        rs = context.runtime_state or {}
        args = rs.get("arguments", rs)
        audio_bytes = base64.b64decode(args["audio_base64"])

        result = voice_identity_manager.recognize(audio_bytes)
        return CapabilityResult(
            success=True,
            result={
                "speaker_id": result.speaker_id,
                "speaker_name": result.speaker_name,
                "role": result.role.value,
                "confidence": result.confidence,
                "enrollment_status": result.enrollment_status,
                "latency_ms": result.latency_ms,
            },
        )
