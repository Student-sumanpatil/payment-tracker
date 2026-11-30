from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
