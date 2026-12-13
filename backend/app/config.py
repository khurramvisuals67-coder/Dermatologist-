"""Configuration. All secrets come from environment variables / .env (never from frontend code)."""
from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # Supabase PostgreSQL connection string (Project Settings > Database > Connection string).
    # The backend connects with owner credentials, so Row Level Security (deny-all for the
    # browser roles) never blocks it, and no database key ever reaches the frontend.
    database_url: str = "postgresql://postgres@localhost:5432/postgres"

    # Groq. The model id is NOT hard-coded: set GROQ_MODEL to the 120B model available to you.
    groq_api_key: str = ""
    groq_model: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # auto = use Groq when key + model are set, else deterministic mock; groq = require Groq; mock = never call Groq
    llm_mode: str = "auto"
    llm_timeout_seconds: float = 8.0
    llm_max_retry_wait_seconds: float = 3.0         # wait at most this long before retrying a rate-limited call

    # Capacity / abuse protection for many patients chatting at once
    db_pool_min: int = 2
    db_pool_max: int = 20
    rate_limit_messages_per_minute: int = 30        # per chat session
    rate_limit_ip_per_minute: int = 120             # per client IP, all public endpoints
    rate_limit_new_sessions_per_hour: int = 30      # per client IP
    verify_attempts_per_10_min: int = 5             # per chat session (stops guessing the test code)
    session_ttl_hours: int = 168                    # a chat session unused for this long can no longer be opened
    trust_proxy_headers: bool = False               # set true only behind a reverse proxy you control (reads X-Forwarded-For)
    llm_max_calls_per_session: int = 8              # cap on Groq calls per chat session PER HOUR (token budget)
    max_open_requests_per_phone: int = 3            # live future chatbot appointments one phone number may hold

    # LOCAL TEST staff login (the production system should use Supabase Auth or similar).
    staff_username: str = "doctor"
    staff_password: str = "change-me"
    jwt_secret: str = "dev-secret-change-me"
    jwt_hours: int = 12

    # LOCAL TEST patient identity check for the chatbot (NOT production authentication).
    patient_test_otp: str = "123456"

    # WhatsApp Cloud API (Meta). Leave empty to run the website chat only.
    whatsapp_verify_token: str = ""          # any secret string you choose; type the same one in Meta's webhook setup
    whatsapp_app_secret: str = ""            # Meta app > Settings > Basic > App secret (verifies the webhook signature)
    whatsapp_access_token: str = ""          # permanent System User token (whatsapp_business_messaging)
    whatsapp_phone_number_id: str = ""       # WhatsApp > API Setup > Phone number ID
    whatsapp_api_version: str = "v23.0"
    whatsapp_graph_base: str = "https://graph.facebook.com"
    whatsapp_messages_per_minute: int = 20   # per sender; the excess is ignored

    # WhatsApp through a self-hosted WAHA gateway (https://waha.devlike.pro). Setting WAHA_URL switches the channel
    # from Meta to WAHA (WHATSAPP_PROVIDER=auto). Webhook from WAHA: POST /api/whatsapp/waha
    whatsapp_provider: str = "auto"          # auto | meta | waha
    waha_url: str = ""                       # e.g. https://waha-production.up.railway.app (no trailing slash)
    waha_api_key: str = ""                   # same value as WAHA_API_KEY on the WAHA service (sent as X-Api-Key)
    waha_session: str = "default"
    waha_webhook_secret: str = ""            # same value as WHATSAPP_HOOK_HMAC_KEY on WAHA (and/or ?token= in the hook URL)
    # Anti-blocking (WAHA "How to avoid blocking"): seen -> typing for a random, length-based time -> stop typing -> send.
    waha_typing: bool = True
    waha_typing_min_seconds: float = 2.0
    waha_typing_max_seconds: float = 8.0
    waha_gap_min_seconds: float = 2.0        # extra random pause between two messages to the same chat
    waha_gap_max_seconds: float = 5.0
    waha_global_gap_seconds: float = 1.0     # at least this long between any two sends from the clinic number
    waha_max_per_chat_per_hour: int = 30     # safety cap (a loop or flood can never spam one person)
    waha_max_per_hour_total: int = 120       # the whole number: above this, messages wait (sent later, never dropped)
    waha_reply_window_days: int = 7          # staff/appointment messages only to people who wrote within this many days
    waha_max_unanswered: int = 4             # at most this many messages in a row without the patient answering
    waha_max_message_age_minutes: int = 15   # older incoming messages (e.g. backlog after WAHA reconnects) get no auto-reply
    waha_loop_messages: int = 15             # this many incoming messages in 5 minutes = a bot/flood: AI is paused for that chat
    waha_health_cache_seconds: int = 60

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    scheduler_enabled: bool = True
    scheduler_interval_minutes: int = 15
    timezone: str = "Asia/Karachi"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def llm_enabled(self) -> bool:
        if self.llm_mode == "mock":
            return False
        return bool(self.groq_api_key and self.groq_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()
