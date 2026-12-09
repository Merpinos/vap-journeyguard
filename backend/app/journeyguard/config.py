from pydantic_settings import BaseSettings, SettingsConfigDict


class JGSettings(BaseSettings):
    """Configuration for JourneyGuard loaded from environment or backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ADMIN_DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/hospital"
    DATABASE_URL: str = "postgresql+asyncpg://jg_app:change_me@localhost:5432/hospital"
    SIM_DATABASE_URL: str = "postgresql+asyncpg://jg_sim:change_me@localhost:5432/hospital"
    REDIS_URL: str = "redis://localhost:6379/0"

    JG_ENABLED: bool = True
    JG_ENV: str = "demo"
    JG_SIMULATION_ENABLED: bool = True

    JG_JWT_SECRET: str = "dev-only-change-me"
    JG_JWT_ALGORITHM: str = "HS256"
    JG_WEBHOOK_HMAC_SECRET: str = "dev-only-change-me"

    MOCK_HOSPITAL_BASE_URL: str = "http://localhost:8000/mock-hospital/v1"
    JG_HOSPITAL_TIMEOUT_S: float = 3.0
    JG_RETRY_BASE_S: float = 5.0
    JG_RETRY_CAP_S: float = 300.0
    JG_RETRY_JITTER_S: float = 3.0
    JG_MAX_ATTEMPTS: int = 5
    JG_VERIFY_FIRST_DELAY_S: float = 30.0
    JG_REPORT_POLL_INTERVAL_S: float = 15.0
    ESCALATION_ACK_TIMEOUT_S: float = 30.0

    LIVEKIT_URL: str = ""
    LIVEKIT_API_KEY: str = ""
    LIVEKIT_API_SECRET: str = ""

    SMALLEST_API_KEY: str = ""
    SMALLEST_TTS_URL: str = "https://waves-api.smallest.ai/api/v1/lightning-v3.1/get_speech"
    SMALLEST_STT_URL: str = "https://waves-api.smallest.ai/api/v1/pulse/get_text"
    SMALLEST_VOICE_ID: str = "chinmayi"
    SMALLEST_STT_LANGUAGE: str = "hi"

    # Phone line (Twilio Media Streams). Off unless both are set: TWILIO_AUTH_TOKEN checks Twilio's request
    # signatures; TELEPHONY_PUBLIC_BASE_URL is the public https URL Twilio reaches this API on (e.g. an ngrok URL).
    TWILIO_AUTH_TOKEN: str = ""
    TELEPHONY_PUBLIC_BASE_URL: str = ""
    TELEPHONY_LANGUAGE: str = "hinglish"

    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_CHAT_MODEL: str = "gpt-5-nano"
    OPENAI_REASONING_EFFORT: str = "minimal"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"


settings = JGSettings()
