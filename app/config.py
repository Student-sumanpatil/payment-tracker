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


@lru_cache
def get_settings() -> Settings:
    return Settings()
