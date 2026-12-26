# backend/app/config.py
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./dev.db"

    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str = ""
    tms_rpm_limit: int = 28  # Safe ceiling under 30 RPM hard limit

    enable_eval_hooks: bool = True

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    groq_api_key: str = ""
    groq_models: str = "llama-3.3-70b-versatile,llama-3.1-8b-instant"

    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "qwen2.5:3b"

    reminder_after_seconds: int = 1800
    poll_interval_seconds: int = 120
    enable_background_poller: bool = False

    # Authentication & RBAC
    session_ttl_hours: int = 72
    seed_demo_users: bool = True
    admin_email: str = "admin@dellivery.in"
    admin_password: str = "Admin@123"

    @property
    def async_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+asyncpg://", 1)
        if url.startswith("postgresql://") and "+asyncpg" not in url:
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def groq_model_list(self) -> list[str]:
        return [m.strip() for m in self.groq_models.split(",") if m.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()