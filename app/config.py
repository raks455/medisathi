from pydantic import field_validator
from pydantic_settings import BaseSettings
from functools import lru_cache

class Settings(BaseSettings):
    DATABASE_URL: str
    # Local .env only: the production (Neon) database, for importing the
    # assistant's documents into it. The server itself never uses it.
    NEON_DATABASE_URL: str | None = None
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    # How long someone stays signed in without opening the app. Every use
    # of the app renews it, so only a phone left unused this long signs out.
    REFRESH_TOKEN_EXPIRE_DAYS: int = 60
    # A refresh token that was just exchanged is accepted again for this
    # long: the answer to the first exchange may never have reached the
    # phone (bad network), and it must not be signed out for that.
    REFRESH_REUSE_GRACE_SECONDS: int = 120
    FIREBASE_SERVICE_ACCOUNT_B64: str | None = None
    FIREBASE_SERVICE_ACCOUNT_FILE: str | None = None   # local: path to the key file
    FIREBASE_SERVICE_ACCOUNT_JSON: str | None = None   # Render: the whole JSON as an env var

    # Medication reminders
    REMINDER_SCHEDULER_ENABLED: bool = True      # run the push-reminder loop in this process
    REMINDER_CHECK_INTERVAL_SECONDS: int = 60
    REMINDER_LOOKBACK_MINUTES: int = 15          # still send a push this late (e.g. after a restart)
    REMINDER_PUSH_DELAY_MINUTES: int = 0         # >0 turns the push into a "you haven't taken it yet" nudge
    # "_v2" also vibrates in a long pattern and blinks the light (for users who
    # cannot hear the sound). Phones with an app from before it existed fall
    # back to their default channel.
    REMINDER_ANDROID_CHANNEL_ID: str = "medication_reminders_v2"
    ALARM_ANDROID_CHANNEL_ID: str = "medication_alarms"     # doses with alert_style "alarm"
    REFILL_REMINDER_HOUR: int = 9                # local hour from which refill reminders are sent
    DOSE_MISSED_AFTER_MINUTES: int = 60          # an unanswered dose counts as missed after this

    # Address phones reach this server at; used in links inside pushes
    # (medicine photos).
    PUBLIC_BASE_URL: str = "https://medisathi-c41p.onrender.com"
    MEDICINE_PHOTO_MAX_MB: int = 3

    # Health records (files are stored in Postgres)
    HEALTH_RECORD_MAX_FILE_MB: int = 10
    HEALTH_RECORD_QUOTA_MB: int = 200            # per user, all folders together

    # Password reset codes, sent by email through Brevo's API (free plan:
    # 300 emails a day). Render's free plan blocks SMTP, so no plain SMTP.
    # Without a key, "Forgot password" answers 503.
    BREVO_API_KEY: str | None = None
    EMAIL_SENDER_ADDRESS: str | None = None      # must be a verified sender in Brevo
    EMAIL_SENDER_NAME: str = "MediSathi"
    PASSWORD_RESET_CODE_MINUTES: int = 15        # how long a code works
    PASSWORD_RESET_MAX_ATTEMPTS: int = 5         # wrong codes before it stops working
    PASSWORD_RESET_RESEND_SECONDS: int = 60      # a new code is sent at most this often

    # Medicine information assistant: answers from trusted documents (RAG).
    # Gemini answers; Groq is tried when Gemini is unavailable. Both have free tiers.
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-3.5-flash"
    GEMINI_FALLBACK_MODEL: str | None = "gemini-3.5-flash-lite"   # when the main one is overloaded
    GROQ_API_KEY: str | None = None              # fallback; leave empty to use Gemini only
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    ASSISTANT_MAX_SEARCHES: int = 4              # tool-call rounds per question
    ASSISTANT_SEARCH_RESULTS: int = 5            # passages per search
    ASSISTANT_MIN_SIMILARITY: float = 0.6        # weaker matches are not shown to the model (bge scores unrelated text ~0.55)
    ASSISTANT_DAILY_QUESTION_LIMIT: int = 30     # per user per 24 hours (each costs an LLM call)
    # Local embedding model (ONNX, ~70 MB, downloaded on first use).
    # Changing it means re-importing every document.
    EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
    EMBEDDING_DIMENSIONS: int = 384
    EMBEDDING_CACHE_DIR: str | None = None       # default: the system temp folder
    ASSISTANT_WARM_UP: bool = True               # load the embedding model at startup

    # Keys pasted into a dashboard often bring spaces, a line break or
    # quotes along; the providers then answer "key not valid".
    @field_validator("GEMINI_API_KEY", "GROQ_API_KEY", "BREVO_API_KEY",
                     "EMAIL_SENDER_ADDRESS", mode="before")
    @classmethod
    def _clean_pasted_value(cls, v):
        if isinstance(v, str):
            v = v.strip().strip("\"'").strip()
            return v or None
        return v

    class Config:
        env_file = ".env"
        case_sensitive = True

@lru_cache()
def get_settings() -> Settings:
    return Settings()

settings = get_settings()