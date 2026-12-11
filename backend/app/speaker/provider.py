from __future__ import annotations

import time
from typing import Protocol

import numpy as np

from app.speaker.models import RecognitionResult, SpeakerRole


class SpeakerEmbeddingProvider(Protocol):
    """Abstract interface for speaker embedding extraction.

    Any backend (resemblyzer, pyannote, ECAPA-TDNN, OmniVoice MCP)
    implements this protocol to plug into the VoiceIdentityManager.
    """

    def extract_embedding(self, audio_bytes: bytes) -> np.ndarray:
        """Extract a fixed-length speaker embedding from raw audio bytes (WAV/PCM)."""
        ...

    @property
    def embedding_dim(self) -> int:
        """Dimensionality of the embedding vector."""
        ...

    @property
    def provider_name(self) -> str:
        """Human-readable provider identifier for diagnostics."""
        ...


class ResemblyzerProvider:
    """Speaker embedding via Resemblyzer (GE2E encoder).

    Lightweight, runs on CPU. English-biased but sufficient for
    owner/guest recognition in a single-household context.
    """

    def __init__(self):
        self._encoder = None

    def _load(self):
        if self._encoder is None:
            from resemblyzer import VoiceEncoder
            self._encoder = VoiceEncoder()
        return self._encoder

    def extract_embedding(self, audio_bytes: bytes) -> np.ndarray:
        import io
        import soundfile as sf
        from resemblyzer import preprocess_wav

        audio_data, sample_rate = sf.read(io.BytesIO(audio_bytes))
        if len(audio_data.shape) > 1:
            audio_data = audio_data.mean(axis=1)
        wav = preprocess_wav(audio_data, source_sr=sample_rate)
        encoder = self._load()
        return encoder.embed_utterance(wav)

    @property
    def embedding_dim(self) -> int:
        return 256

    @property
    def provider_name(self) -> str:
        return "resemblyzer"


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, dtype=np.float64).ravel()
    b = np.asarray(b, dtype=np.float64).ravel()
    norm_a, norm_b = np.linalg.norm(a), np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))
