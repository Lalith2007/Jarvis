import logging
import os
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# backend/
BASE_DIR = Path(__file__).resolve().parents[2]

DESKTOP_LOCAL_ONLY = os.getenv("JARVIS_DESKTOP_LOCAL_ONLY") == "1"
DESKTOP_STATE = Path(os.environ["JARVIS_DESKTOP_STATE_DIR"]) if DESKTOP_LOCAL_ONLY else None

# GUI startup does not inherit development credentials or opt into hosted access.
if not DESKTOP_LOCAL_ONLY:
    load_dotenv(BASE_DIR / ".env")


class Settings:
    DESKTOP_LOCAL_ONLY = DESKTOP_LOCAL_ONLY
    DESKTOP_FIXTURE = False  # Set only by the separately packaged test entrypoint.

    # NVIDIA / LLM
    NVIDIA_API_KEY = None if DESKTOP_LOCAL_ONLY else os.getenv("NVIDIA_API_KEY")
    BASE_URL = None if DESKTOP_LOCAL_ONLY else os.getenv("BASE_URL")
    DEFAULT_MODEL = os.getenv("DEFAULT_MODEL")  # Fallback preference, not a routing filter.
    LLM_MODEL_OVERRIDE = os.getenv("LLM_MODEL_OVERRIDE")  # Explicit single-route restriction.
    NVIDIA_DISCOVERY_ENABLED = not DESKTOP_LOCAL_ONLY and (os.getenv("JARVIS_NVIDIA_DISCOVERY") == "1"
                                                           or os.getenv("JARVIS_PROBE_ON_STARTUP") == "1")
    NVIDIA_REFRESH_INTERVAL_SECONDS = max(60, int(os.getenv("JARVIS_NVIDIA_REFRESH_SECONDS", "3600")))
    NVIDIA_REFRESH_MIN_SECONDS = max(15, int(os.getenv("JARVIS_NVIDIA_REFRESH_MIN_SECONDS", "30")))
    MODEL_WORKFLOW_ENABLED = os.getenv("JARVIS_MODEL_WORKFLOW_ENABLED") == "1"

    # Obsidian vault. VAULT_PATH is the canonical name; OBSIDIAN_VAULT is kept
    # as an alias for backward compatibility. Both resolve to the same value.
    OBSIDIAN_VAULT = (str(DESKTOP_STATE / "vault") if DESKTOP_STATE is not None
                      else os.getenv("OBSIDIAN_VAULT") or os.getenv("VAULT_PATH"))
    VAULT_PATH = (str(DESKTOP_STATE / "vault") if DESKTOP_STATE is not None
                  else os.getenv("VAULT_PATH") or os.getenv("OBSIDIAN_VAULT"))

    # Transcript files are opt-in and remain local to the configured vault.
    STORE_CHAT_TRANSCRIPTS = os.getenv("JARVIS_STORE_CHAT_TRANSCRIPTS") == "1"

    # API token (see main.py require_api_token middleware)
    API_TOKEN = os.getenv("JARVIS_API_TOKEN")

    # Voice Subsystem
    VOICE_PROFILE = os.getenv("VOICE_PROFILE", "Jarvis2")

    # STT (Speech-to-Text)
    STT_LANGUAGE = os.getenv("STT_LANGUAGE", "en")
    STT_LANGUAGE_MODE = os.getenv("STT_LANGUAGE_MODE", "fixed")
    STT_INITIAL_PROMPT = os.getenv("STT_INITIAL_PROMPT", "Jarvis, Hermes, Athena, OmniVoice")
    STT_AUDIO_BITRATE = int(os.getenv("STT_AUDIO_BITRATE", "128000"))

    # Athena
    ATHENA_CONFIDENCE_THRESHOLD = float(os.getenv("ATHENA_CONFIDENCE_THRESHOLD", "0.80"))

    # LLM request bounds — prevent a slow/stuck provider from hanging forever.
    LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "60"))
    LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))

    # Wake Greeting
    GREETING_ENABLED = os.getenv("GREETING_ENABLED", "true").lower() == "true"
    GREETING_COOLDOWN_SECONDS = int(os.getenv("GREETING_COOLDOWN_SECONDS", "300"))
    SESSION_TIMEOUT_SECONDS = int(os.getenv("SESSION_TIMEOUT_SECONDS", "1800"))

    @classmethod
    def validate(cls) -> None:
        """
        Fail-fast validation of required configuration. Call at application
        startup so a misconfigured deployment errors clearly instead of failing
        cryptically on the first LLM call.
        """
        missing = [] if DESKTOP_LOCAL_ONLY or cls.NVIDIA_API_KEY else ["NVIDIA_API_KEY"]
        if missing:
            raise RuntimeError(
                "Missing required environment variables: "
                + ", ".join(missing)
                + ". Set them in backend/.env or the process environment."
            )
        if not cls.VAULT_PATH:
            logger.warning(
                "No OBSIDIAN_VAULT/VAULT_PATH configured — vault-backed features "
                "(memory, documents) will be unavailable."
            )


settings = Settings()
