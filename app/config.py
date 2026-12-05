from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "production" turns on stricter checks and switches the demo-data command off.
    environment: Literal["development", "production"] = "development"
    database_url: str
    secret_key: str = Field(min_length=32)
    access_token_expire_minutes: int = 30
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    max_accounts_per_user: int = 5
    max_failed_pins: int = 3
    # Simulated bank timings, in seconds
    settle_delay_seconds: int = 3      # how long a normal payment stays PENDING
    slow_delay_seconds: int = 30       # amounts ending in .17
    retry_delay_seconds: int = 5       # when the bank has not answered yet
    payment_expiry_seconds: int = 120  # PENDING longer than this becomes FAILED
    # AI categorization. Keyword rules and the user's corrections always run first.
    ml_enabled: bool = True
    ml_threshold: float = Field(default=0.80, ge=0, le=1)  # below this: unsure
    gemini_api_key: SecretStr | None = None  # empty means the LLM is switched off
    llm_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: float = Field(default=3.0, gt=0, le=15)
    llm_daily_limit: int = Field(default=200, ge=0)  # new answers per day
    # Spending questions and AI-written summaries. llm_daily_limit also caps how
    # many of these the whole app sends in a day (counted separately).
    llm_insight_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    llm_user_daily_limit: int = Field(default=30, ge=0)  # requests per user per day

    @model_validator(mode="after")
    def _production_checks(self) -> "Settings":
        if self.environment == "production":
            key = self.secret_key.lower()
            if (len(set(self.secret_key)) < 10
                    or any(w in key for w in ("change", "example", "secret", "test", "password"))):
                raise ValueError("SECRET_KEY looks like a placeholder; "
                                 "generate a random one for production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
