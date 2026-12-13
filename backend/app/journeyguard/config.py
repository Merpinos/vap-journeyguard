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

    # When the caller has finished their turn (app/voice_agent/turn_taking.py). Seconds of silence after they stop
    # speaking: a finished sentence; an unfinished one ("my number is...", "tomorrow at..."); part-way through a
    # mobile number. A reply is still held if they carry on talking before Vaani speaks.
    VOICE_TURN_COMPLETE_SILENCE_S: float = 1.6
    VOICE_TURN_INCOMPLETE_SILENCE_S: float = 3.5
    VOICE_TURN_PHONE_SILENCE_S: float = 5.0
    VOICE_TURN_SEGMENT_WAIT_S: float = 20.0  # the caller started speaking: the longest wait for that speech

    # Phone line (Twilio Media Streams). Off unless both are set: TWILIO_AUTH_TOKEN checks Twilio's request
    # signatures; TELEPHONY_PUBLIC_BASE_URL is the public https URL Twilio reaches this API on (e.g. an ngrok URL).
    TWILIO_AUTH_TOKEN: str = ""
    TELEPHONY_PUBLIC_BASE_URL: str = ""
    TELEPHONY_LANGUAGE: str = "hinglish"

    # Web call page (/call): a caller talks to the receptionist from any phone's browser, no phone provider needed.
    # From this machine (localhost) it always works. Anyone else needs the link with WEB_CALL_KEY (/call?k=...);
    # with no key set, nobody else can call, so a public tunnel never exposes it by accident.
    WEB_CALL_ENABLED: bool = True
    WEB_CALL_KEY: str = ""
    WEB_CALL_MAX_CONCURRENT: int = 4
    WEB_CALL_SESSIONS_PER_HOUR: int = 20
    WEB_CALL_MAX_MINUTES: int = 15
    WEB_CALL_IDLE_MINUTES: int = 3

    # Hosted console (visitors reach it over the internet, not on this machine): the console asks for its demo tokens
    # with this code, which the private link carries once (/?access=...). Empty means only this machine gets tokens.
    CONSOLE_ACCESS_CODE: str = ""
    # Public deployment (the API itself faces the internet, e.g. on Render): the mock hospital, which has no sign-in,
    # and the API docs answer only this machine, apart from the console's lab-release step with its access code.
    PUBLIC_DEPLOYMENT: bool = False
    # Extra browser origins allowed to call the API, comma-separated (the hosted console's address).
    CORS_ORIGINS: str = ""

    # Desk phone alerts (ntfy, free, no account): when the receptionist hands a caller to a person or raises an
    # emergency, the front-desk phone gets a push with a call-back button. Off unless DESK_ALERT_NTFY_TOPIC is set.
    # Anyone who knows a topic on the public ntfy.sh server can read it: use a long random topic, or run your own
    # ntfy server (DESK_ALERT_NTFY_SERVER) with an access token (DESK_ALERT_NTFY_TOKEN).
    DESK_ALERT_NTFY_SERVER: str = "https://ntfy.sh"
    DESK_ALERT_NTFY_TOPIC: str = ""
    DESK_ALERT_NTFY_TOKEN: str = ""
    DESK_ALERT_DASHBOARD_URL: str = ""

    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_CHAT_MODEL: str = "gpt-5-nano"
    OPENAI_REASONING_EFFORT: str = "minimal"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"


settings = JGSettings()
