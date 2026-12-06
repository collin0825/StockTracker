from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=('../.env','.env'), extra='ignore')
    database_url: str = 'postgresql+psycopg://twstock:twstock@127.0.0.1:55432/twstock'
    app_token: str = ''
    llm_enabled: bool = False
    allow_paid_llm: bool = False
    telegram_enabled: bool = False
    telegram_bot_token: str = ''
    telegram_chat_id: str = ''
    finmind_token: str = ''
    alpha_vantage_api_key: str = ''
    fred_api_key: str = ''
    openai_api_key: str = ''
    gemini_api_key: str = ''
    anthropic_api_key: str = ''
    ollama_base_url: str = ''
    llm_extra_hosts: str = ''
    data_extra_hosts: str = ''
    scheduler_enabled: bool = False
    timezone: str = 'Asia/Taipei'
    cors_origins: str = 'http://127.0.0.1:5173,http://localhost:5173'
    request_timeout: int = 20
    sec_user_agent: str = ''
    market_ingest_token: str = ''
    credential_encryption_key: str = ''


@lru_cache
def settings():
    return Settings()
